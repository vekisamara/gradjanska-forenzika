"""Isolated, recoverable SQLite storage for independent meteorological references."""
from __future__ import annotations

import datetime as dt
import base64
import hashlib
import json
import os
import stat
import sqlite3
from pathlib import Path
from typing import Iterable
from urllib.parse import quote

from .adapter import AcquisitionPlan, SourceError, SourceResponse
from .metar import ADAPTER_VERSION, MetarObservation, archive_response

UTC = dt.timezone.utc
SCHEMA_VERSION = 1


SCHEMA = """
CREATE TABLE IF NOT EXISTS schema_version(version INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS acquisition(
  acquisition_id TEXT PRIMARY KEY, source_id TEXT NOT NULL, adapter_version TEXT NOT NULL,
  requested_at_utc TEXT NOT NULL, completed_at_utc TEXT NOT NULL, http_status INTEGER,
  content_type TEXT, byte_count INTEGER NOT NULL, response_sha256 TEXT, raw_path TEXT,
  request_url TEXT NOT NULL, validation_status TEXT NOT NULL, error_kind TEXT, error_detail TEXT
);
CREATE TABLE IF NOT EXISTS metar_report(
  report_id INTEGER PRIMARY KEY, acquisition_id TEXT NOT NULL REFERENCES acquisition(acquisition_id),
  source_id TEXT NOT NULL, station_id TEXT NOT NULL, observation_epoch INTEGER NOT NULL,
  observation_time_utc TEXT NOT NULL, report_time_raw TEXT, receipt_time_raw TEXT,
  raw_report TEXT NOT NULL, raw_report_sha256 TEXT NOT NULL, latitude REAL, longitude REAL,
  elevation_m REAL, UNIQUE(source_id,station_id,observation_epoch,raw_report_sha256)
);
CREATE INDEX IF NOT EXISTS metar_report_time_idx ON metar_report(station_id, observation_epoch);
CREATE TABLE IF NOT EXISTS metar_report_acquisition(
  report_id INTEGER NOT NULL REFERENCES metar_report(report_id),
  acquisition_id TEXT NOT NULL REFERENCES acquisition(acquisition_id),
  PRIMARY KEY(report_id,acquisition_id)
);
CREATE TABLE IF NOT EXISTS metar_value(
  report_id INTEGER NOT NULL REFERENCES metar_report(report_id), field TEXT NOT NULL,
  raw_value TEXT, numeric_value REAL, unit TEXT, derivation TEXT, quality_flags_json TEXT NOT NULL,
  PRIMARY KEY(report_id,field)
);
CREATE TABLE IF NOT EXISTS integrity_check(
  checked_at_utc TEXT PRIMARY KEY, acquisition_count INTEGER NOT NULL, report_count INTEGER NOT NULL,
  raw_blob_count INTEGER NOT NULL, status TEXT NOT NULL, detail TEXT NOT NULL
);
"""


def _utc_now() -> str:
    return dt.datetime.now(UTC).isoformat(timespec="seconds")


class ReferenceStore:
    """Reference-only store. Caller supplies a distinct root; no municipal path is accepted."""

    def __init__(self, root: Path):
        self.root = Path(root).resolve()
        self.raw_root = self.root / "raw"
        self.pending_root = self.root / "pending"
        self.database = self.root / "reference.sqlite3"
        self.root.mkdir(parents=True, exist_ok=True)
        self.raw_root.mkdir(parents=True, exist_ok=True)
        self.pending_root.mkdir(parents=True, exist_ok=True)
        self.initialize()

    def _connect(self) -> sqlite3.Connection:
        con = sqlite3.connect(self.database, timeout=20)
        con.execute("PRAGMA foreign_keys=ON")
        con.execute("PRAGMA busy_timeout=20000")
        return con

    def initialize(self) -> None:
        con = self._connect()
        try:
            # Rollback-journal mode allows a mode=ro verifier to run without
            # SQLite creating a WAL shared-memory sidecar just to read.
            con.executescript("PRAGMA journal_mode=DELETE; PRAGMA synchronous=FULL;" + SCHEMA)
            row = con.execute("SELECT version FROM schema_version LIMIT 1").fetchone()
            if row is None:
                con.execute("INSERT INTO schema_version(version) VALUES(?)", (SCHEMA_VERSION,))
            elif row[0] != SCHEMA_VERSION:
                raise SourceError(f"unsupported reference schema version: {row[0]}")
            con.commit()
        finally:
            con.close()

    def record(self, response: SourceResponse, plan: AcquisitionPlan,
               observations: Iterable[MetarObservation] = (), *, validation_status: str | None = None) -> str:
        """Publish RAW first, then commit acquisition and reports atomically in SQLite.

        An fsynced exact-response pending record precedes RAW and SQLite publication.
        A crash at any later point can replay that record idempotently; SQLite
        commits acquisition and reports together while the content-addressed RAW
        body remains immutable.
        """
        if response.source_id != "aviationweather-metar" or plan.source_id != response.source_id:
            raise SourceError("reference store only accepts matching independent METAR source IDs")
        acquisition_id = response.acquisition_id
        if not acquisition_id:
            raise SourceError("response must have an acquisition_id")
        items = tuple(observations)
        if any(obs.source_id != response.source_id or obs.station_id != "LQBK" for obs in items):
            raise SourceError("this acceptance store only accepts parsed LQBK METAR observations")
        pending_path = self.pending_root / f"{acquisition_id}.json"
        pending = {
            "acquisition_id": acquisition_id, "source_id": response.source_id,
            "request_url": response.request_url, "requested_at_utc": response.requested_at_utc,
            "completed_at_utc": response.completed_at_utc, "http_status": response.http_status,
            "content_type": response.content_type, "error_kind": response.error_kind,
            "error_detail": response.error_detail, "retry_after_seconds": response.retry_after_seconds,
            "validation_status": validation_status or ("parsed" if response.http_status == 200 else "http_error"),
            "raw_body_b64": base64.b64encode(response.raw_body).decode("ascii"),
            "raw_body_sha256": hashlib.sha256(response.raw_body).hexdigest(),
        }
        if pending_path.exists():
            existing = json.loads(pending_path.read_text(encoding="utf-8"))
            if existing != pending:
                raise SourceError("pending acquisition ID collision or changed response")
        else:
            self._atomic_json(pending_path, pending)
        provenance = archive_response(self.raw_root, response, plan)
        digest = provenance["sha256"]
        raw_path = provenance["raw_path"]
        valid = validation_status or ("parsed" if response.http_status == 200 else "http_error")
        con = self._connect()
        try:
            with con:
                con.execute("""INSERT OR IGNORE INTO acquisition VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                            (acquisition_id, response.source_id, ADAPTER_VERSION, response.requested_at_utc,
                             response.completed_at_utc, response.http_status, response.content_type,
                             response.byte_count, digest, raw_path, response.request_url, valid,
                             response.error_kind, response.error_detail))
                existing = con.execute("SELECT response_sha256 FROM acquisition WHERE acquisition_id=?", (acquisition_id,)).fetchone()
                if existing is None or existing[0] != digest:
                    raise SourceError("acquisition ID collision or inconsistent response digest")
                for obs in items:
                    con.execute("""INSERT OR IGNORE INTO metar_report
                      (acquisition_id,source_id,station_id,observation_epoch,observation_time_utc,
                       report_time_raw,receipt_time_raw,raw_report,raw_report_sha256,latitude,longitude,elevation_m)
                      VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",
                                (acquisition_id, obs.source_id, obs.station_id, obs.source_time_raw,
                                 obs.source_time_utc, obs.report_time_raw, obs.receipt_time_raw, obs.raw_report,
                                 obs.report_sha256, obs.latitude, obs.longitude, obs.elevation_m))
                    report_id = con.execute("""SELECT report_id FROM metar_report WHERE source_id=? AND station_id=?
                      AND observation_epoch=? AND raw_report_sha256=?""",
                                            (obs.source_id, obs.station_id, obs.source_time_raw, obs.report_sha256)).fetchone()[0]
                    con.execute("INSERT OR IGNORE INTO metar_report_acquisition VALUES(?,?)", (report_id, acquisition_id))
                    values = (
                        ("temperature", obs.temperature_c, "C", None),
                        ("dewpoint", obs.dewpoint_c, "C", None),
                        ("relative_humidity", obs.relative_humidity_percent, "%", "derived_magnus_from_temp_dewpoint" if obs.relative_humidity_percent is not None else None),
                        ("wind_speed", obs.wind_speed_knots, "knots", None),
                        ("wind_gust", obs.wind_gust_knots, "knots", None),
                        ("wind_direction", obs.wind_direction_deg_from_true_north, "degrees_from_true_north", None),
                        ("altimeter_setting", obs.altimeter_setting_raw, obs.altimeter_setting_unit, None),
                    )
                    for field, numeric, unit, derivation in values:
                        con.execute("INSERT OR IGNORE INTO metar_value VALUES(?,?,?,?,?,?,?)",
                                    (report_id, field, None if numeric is None else str(numeric), numeric,
                                     unit, derivation, json.dumps(obs.quality_flags)))
            pending_path.unlink(missing_ok=True)
            self._fsync_dir(self.pending_root)
            return acquisition_id
        finally:
            con.close()

    @staticmethod
    def _fsync_dir(path: Path) -> None:
        fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)

    def _atomic_json(self, target: Path, value: dict[str, object]) -> None:
        data = (json.dumps(value, sort_keys=True, separators=(",", ":")) + "\n").encode("utf-8")
        temp = self.pending_root / f".{target.name}.{os.urandom(8).hex()}.tmp"
        fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        try:
            view = memoryview(data)
            while view:
                written = os.write(fd, view)
                if written <= 0:
                    raise OSError("short pending journal write")
                view = view[written:]
            os.fsync(fd)
        finally:
            os.close(fd)
        os.replace(temp, target)
        self._fsync_dir(self.pending_root)

    def recover_pending(self, adapter, plan: AcquisitionPlan) -> int:
        """Finish interrupted acquisitions from fsynced exact response bytes."""
        recovered = 0
        for path in sorted(self.pending_root.glob("*.json")):
            value = json.loads(path.read_text(encoding="utf-8"))
            body = base64.b64decode(value["raw_body_b64"], validate=True)
            if hashlib.sha256(body).hexdigest() != value["raw_body_sha256"]:
                raise SourceError(f"pending response digest mismatch: {path.name}")
            if value["source_id"] != plan.source_id or value["acquisition_id"] != path.stem:
                raise SourceError(f"pending response identity mismatch: {path.name}")
            response = SourceResponse(value["source_id"], value["request_url"], value["requested_at_utc"],
                                      value["completed_at_utc"], value["http_status"], value["content_type"],
                                      body, value["error_kind"], value["error_detail"],
                                      value["retry_after_seconds"], value["acquisition_id"])
            observations = adapter.parse(response) if response.http_status == 200 else ()
            self.record(response, plan, observations, validation_status=value["validation_status"])
            recovered += 1
        return recovered

    def verify(self) -> dict[str, object]:
        """Perform strictly read-only integrity verification of this existing store."""
        return self.verify_readonly(self.root)

    def verify_and_record_audit(self) -> dict[str, object]:
        """Operational verification that additionally appends an audit row."""
        result = self.verify()
        con = self._connect()
        try:
            with con:
                con.execute("INSERT OR REPLACE INTO integrity_check VALUES(?,?,?,?,?,?)",
                            (result["checked_at_utc"], result["acquisitions"], result["reports"],
                             result["raw_blobs"], result["status"], result["detail"]))
        finally:
            con.close()
        return result

    @classmethod
    def verify_readonly(cls, root: Path) -> dict[str, object]:
        """Verify an existing store without creating or changing filesystem state."""
        checked = _utc_now()
        root = Path(root).absolute()
        database = root / "reference.sqlite3"
        raw_root = root / "raw"
        pending_root = root / "pending"
        base = {"checked_at_utc": checked, "acquisitions": 0, "reports": 0,
                "raw_blobs": 0, "detail": ""}
        if not root.is_dir() or root.is_symlink() or not database.exists():
            return {**base, "status": "NOT_ASSESSED", "detail": "reference database or storage root is missing"}
        try:
            database_stat = database.lstat()
        except OSError:
            return {**base, "status": "NOT_ASSESSED", "detail": "reference database cannot be inspected"}
        if not stat.S_ISREG(database_stat.st_mode) or database_stat.st_nlink != 1:
            return {**base, "status": "FAIL", "detail": "reference database is not a single-link regular file"}
        if not raw_root.is_dir() or raw_root.is_symlink() or not pending_root.is_dir() or pending_root.is_symlink():
            return {**base, "status": "FAIL", "detail": "RAW or pending storage directory is missing or unsafe"}
        if any(Path(str(database) + suffix).exists() for suffix in ("-journal", "-wal", "-shm")):
            return {**base, "status": "NOT_ASSESSED", "detail": "SQLite sidecar exists; read-only verifier will not recover or create journal state"}
        try:
            with database.open("rb") as stream:
                header = stream.read(100)
        except OSError:
            return {**base, "status": "NOT_ASSESSED", "detail": "reference database header cannot be read"}
        if len(header) < 100 or header[:16] != b"SQLite format 3\x00":
            return {**base, "status": "FAIL", "detail": "reference database header is invalid"}
        if header[18:20] != b"\x01\x01":
            return {**base, "status": "NOT_ASSESSED", "detail": "database is not in quiescent rollback-journal mode"}

        errors: list[str] = []
        quoted = quote(str(database), safe="/")
        try:
            con = sqlite3.connect(f"file:{quoted}?mode=ro", uri=True, timeout=20)
        except sqlite3.Error as exc:
            return {**base, "status": "FAIL", "detail": f"sqlite_read_open:{type(exc).__name__}"}
        try:
            con.execute("PRAGMA query_only=ON")
            con.execute("PRAGMA busy_timeout=20000")
            version = con.execute("SELECT version FROM schema_version LIMIT 1").fetchone()
            if version is None or version[0] != SCHEMA_VERSION:
                return {**base, "status": "FAIL", "detail": "schema version is missing or unsupported"}
            integrity = con.execute("PRAGMA integrity_check").fetchone()[0]
            if integrity != "ok":
                errors.append(f"sqlite_integrity:{integrity}")
            fk = con.execute("PRAGMA foreign_key_check").fetchall()
            if fk:
                errors.append(f"foreign_keys:{len(fk)}")
            acquisitions = con.execute("SELECT acquisition_id,raw_path,response_sha256 FROM acquisition WHERE raw_path IS NOT NULL").fetchall()
            report_count = con.execute("SELECT count(*) FROM metar_report").fetchone()[0]
            orphan_values = con.execute("SELECT count(*) FROM metar_value v LEFT JOIN metar_report r USING(report_id) WHERE r.report_id IS NULL").fetchone()[0]
            if orphan_values:
                errors.append(f"orphan_values:{orphan_values}")
            acquisition_count = con.execute("SELECT count(*) FROM acquisition").fetchone()[0]
            missing_body_refs = con.execute("SELECT count(*) FROM acquisition WHERE http_status IS NOT NULL AND (raw_path IS NULL OR response_sha256 IS NULL)").fetchone()[0]
            if missing_body_refs:
                errors.append(f"acquisition_raw_reference_missing:{missing_body_refs}")
            report_refs = con.execute("""SELECT count(*) FROM metar_report r LEFT JOIN acquisition a ON a.acquisition_id=r.acquisition_id
                 WHERE a.acquisition_id IS NULL""").fetchone()[0]
            if report_refs:
                errors.append(f"report_acquisition_reference_missing:{report_refs}")
            report_rows = con.execute("SELECT report_id,raw_report,raw_report_sha256 FROM metar_report").fetchall()
        except sqlite3.Error as exc:
            return {**base, "status": "FAIL", "detail": f"sqlite_read_check:{type(exc).__name__}"}
        finally:
            con.close()
        for report_id, raw_report, expected_digest in report_rows:
            if hashlib.sha256(raw_report.encode("utf-8")).hexdigest() != expected_digest:
                errors.append(f"report_hash_mismatch:{report_id}")
        referenced = set()
        for _, rel, expected in acquisitions:
            if not isinstance(rel, str) or not isinstance(expected, str):
                errors.append(f"invalid_raw_reference:{rel}")
                continue
            candidate = raw_root / rel
            try:
                metadata = candidate.lstat()
            except OSError:
                errors.append(f"missing_or_escaped_raw:{rel}")
                continue
            if not stat.S_ISREG(metadata.st_mode) or metadata.st_nlink != 1:
                errors.append(f"unsafe_raw_file_type_or_links:{rel}")
                continue
            path = candidate.resolve()
            if raw_root.resolve() not in path.parents or not path.is_file():
                errors.append(f"missing_or_escaped_raw:{rel}")
                continue
            actual = hashlib.sha256(path.read_bytes()).hexdigest()
            if actual != expected:
                errors.append(f"raw_hash_mismatch:{rel}")
            referenced.add(path)
        blobs = {p.resolve() for p in raw_root.rglob("*.json") if p.is_file()}
        unreferenced = blobs - referenced
        if unreferenced:
            errors.append(f"unreferenced_raw_blobs:{len(unreferenced)}")
        pending_count = len(list(pending_root.glob("*.json")))
        if pending_count:
            errors.append(f"pending_recovery_records:{pending_count}")
        pending_temps = len(list(pending_root.glob("*.tmp")))
        if pending_temps:
            errors.append(f"pending_temporary_files:{pending_temps}")
        status = "PASS" if not errors else "FAIL"
        detail = ";".join(errors) if errors else "sqlite and all RAW response digests verified"
        return {"status": status, "checked_at_utc": checked, "acquisitions": acquisition_count,
                "reports": report_count, "raw_blobs": len(blobs), "detail": detail}
