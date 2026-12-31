"""Sanitized, read-only-consumer analytics publication for the METAR store.

The source database is opened read-only and copied with SQLite's Backup API.
Only a small allow-listed projection is atomically published; source RAW paths,
request URLs and service configuration are never copied to the analytics file.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import stat
import re
import sqlite3
import tempfile
from pathlib import Path
from urllib.parse import quote

UTC = dt.timezone.utc
KNOT_TO_MPS = 0.514444

ANALYTICS_SCHEMA = """
PRAGMA journal_mode=DELETE;
PRAGMA synchronous=FULL;
CREATE TABLE metar_observation(
  report_id INTEGER PRIMARY KEY,
  station_id TEXT NOT NULL,
  observation_epoch INTEGER NOT NULL,
  observation_time_utc TEXT NOT NULL,
  report_time_raw TEXT,
  receipt_time_raw TEXT,
  raw_report TEXT NOT NULL,
  raw_report_sha256 TEXT NOT NULL,
  latitude REAL,
  longitude REAL,
  elevation_m REAL,
  temperature_c REAL,
  dewpoint_c REAL,
  relative_humidity_percent REAL,
  wind_speed_knots REAL,
  wind_speed_mps REAL,
  wind_gust_knots REAL,
  wind_gust_mps REAL,
  wind_direction_degrees REAL,
  wind_direction_state TEXT NOT NULL,
  altimeter_hpa REAL,
  altimeter_field_unit TEXT,
  source_acquisition_count INTEGER NOT NULL,
  quality_flags_json TEXT NOT NULL
);
CREATE INDEX metar_observation_time_idx ON metar_observation(observation_epoch,station_id);
CREATE TABLE metar_acquisition(
  acquisition_id TEXT PRIMARY KEY,
  requested_at_utc TEXT NOT NULL,
  completed_at_utc TEXT NOT NULL,
  http_status INTEGER,
  validation_status TEXT NOT NULL,
  error_kind TEXT
);
CREATE TABLE metar_integrity(
  checked_at_utc TEXT PRIMARY KEY,
  status TEXT NOT NULL,
  acquisition_count INTEGER NOT NULL,
  report_count INTEGER NOT NULL,
  raw_blob_count INTEGER NOT NULL,
  detail TEXT NOT NULL
);
CREATE TABLE analytics_publication(
  published_at_utc TEXT PRIMARY KEY,
  source_report_count INTEGER NOT NULL,
  source_acquisition_count INTEGER NOT NULL
);
"""


def _now() -> str:
    return dt.datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


def _readonly_database(path: Path) -> sqlite3.Connection:
    quoted = quote(str(path.absolute()), safe="/")
    con = sqlite3.connect(f"file:{quoted}?mode=ro", uri=True, timeout=30)
    con.execute("PRAGMA query_only=ON")
    con.execute("PRAGMA busy_timeout=30000")
    return con


def _source_snapshot(path: Path) -> sqlite3.Connection:
    """Return a consistent in-memory snapshot copied through SQLite Backup API."""
    if path.is_symlink() or not path.is_file():
        raise FileNotFoundError(f"METAR source database is missing or unsafe: {path}")
    if path.stat().st_nlink != 1:
        raise ValueError("METAR source database must be a single-link regular file")
    source = _readonly_database(path)
    target = sqlite3.connect(":memory:", timeout=30)
    try:
        source.backup(target, pages=256, sleep=0.05)
        target.execute("PRAGMA query_only=ON")
        if target.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise sqlite3.DatabaseError("source snapshot integrity_check failed")
        return target
    except Exception:
        target.close()
        raise
    finally:
        source.close()


def _value_map(source: sqlite3.Connection, report_id: int) -> tuple[dict[str, tuple], list[str]]:
    values = {row[0]: row[1:] for row in source.execute(
        "SELECT field,raw_value,numeric_value,unit,derivation,quality_flags_json "
        "FROM metar_value WHERE report_id=?", (report_id,))}
    flags: set[str] = set()
    for row in values.values():
        try:
            decoded = json.loads(row[4] or "[]")
            if isinstance(decoded, list):
                flags.update(str(item) for item in decoded)
        except (TypeError, json.JSONDecodeError):
            pass
    return values, sorted(flags)


def _number(values: dict[str, tuple], field: str) -> float | None:
    row = values.get(field)
    return None if row is None else row[1]


def _state(raw_report: str, wind_speed: float | None, flags: list[str]) -> str:
    if wind_speed == 0:
        return "CALM"
    if "wind_direction_variable" in flags or re.search(r"\bVRB\d{2,3}KT\b", raw_report):
        return "VARIABLE"
    if re.search(r"\b00000KT\b", raw_report):
        return "CALM"
    if re.search(r"\b\d{3}\d{2,3}KT\b", raw_report):
        return "DIRECTION"
    return "NOT_REPORTED"


def publish_metar_analytics(source_database: Path, target_database: Path) -> dict[str, object]:
    """Create and atomically publish a compact standalone METAR analytics DB."""
    source_database = Path(source_database).absolute()
    target_database = Path(target_database).absolute()
    if source_database == target_database:
        raise ValueError("analytics target must differ from evidence database")
    target_database.parent.mkdir(parents=True, exist_ok=True)
    if target_database.is_symlink():
        raise ValueError("analytics target must not be a symlink")
    # Keep writable staging under an owner-only sibling directory on the same
    # filesystem. Grafana can traverse the publication directory but cannot
    # reach this staging area, even during the final mode change before rename.
    staging_directory = target_database.parent / ".staging"
    if staging_directory.is_symlink():
        raise ValueError("analytics staging directory must not be a symlink")
    staging_directory.mkdir(mode=0o700, exist_ok=True)
    staging_stat = staging_directory.lstat()
    if (not stat.S_ISDIR(staging_stat.st_mode) or staging_stat.st_uid != os.geteuid()
            or stat.S_IMODE(staging_stat.st_mode) & 0o077):
        raise ValueError("analytics staging directory must be owned by publisher and mode 0700")
    source = _source_snapshot(source_database)
    temp_path: Path | None = None
    try:
        fd, name = tempfile.mkstemp(prefix=f".{target_database.name}.", suffix=".staging", dir=staging_directory)
        os.close(fd)
        temp_path = Path(name)
        out = sqlite3.connect(temp_path)
        try:
            out.executescript(ANALYTICS_SCHEMA)
            report_rows = source.execute("""SELECT report_id,station_id,observation_epoch,
              observation_time_utc,report_time_raw,receipt_time_raw,raw_report,
              raw_report_sha256,latitude,longitude,elevation_m FROM metar_report
              ORDER BY observation_epoch,station_id,report_id""").fetchall()
            for (report_id, station, epoch, stamp, report_time, receipt_time, raw, digest,
                 lat, lon, elev) in report_rows:
                values, flags = _value_map(source, report_id)
                speed, gust = _number(values, "wind_speed"), _number(values, "wind_gust")
                direction = _number(values, "wind_direction")
                acquisition_count = source.execute(
                    "SELECT count(*) FROM metar_report_acquisition WHERE report_id=?", (report_id,)
                ).fetchone()[0]
                # altim was decoded by AWC's JSON contract in hPa. Never infer
                # this field's unit from Q####/A#### tokens in raw_report.
                pressure_row = values.get("altimeter_setting")
                # Legacy rows may have been mislabeled from the raw A####
                # encoding. numeric_value is the decoded AWC JSON `altim`
                # number; the verified JSON contract is hPa for every row.
                pressure = pressure_row[1] if pressure_row else None
                out.execute("""INSERT INTO metar_observation VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (report_id, station, epoch, stamp, report_time, receipt_time, raw, digest,
                     lat, lon, elev, _number(values, "temperature"), _number(values, "dewpoint"),
                     _number(values, "relative_humidity"), speed,
                     speed * KNOT_TO_MPS if speed is not None else None, gust,
                     gust * KNOT_TO_MPS if gust is not None else None, direction,
                     _state(raw, speed, flags), pressure, "hPa" if pressure is not None else None,
                     acquisition_count, json.dumps(flags, separators=(",", ":"))))
            for row in source.execute("""SELECT acquisition_id,requested_at_utc,completed_at_utc,
                    http_status,validation_status,error_kind FROM acquisition"""):
                out.execute("INSERT INTO metar_acquisition VALUES(?,?,?,?,?,?)", row)
            for checked_at, status, acq_count, report_count, blob_count in source.execute(
                    "SELECT checked_at_utc,status,acquisition_count,report_count,raw_blob_count FROM integrity_check"):
                # Do not copy filesystem paths or verifier diagnostics into the
                # Grafana-facing database; status and counts are sufficient.
                summary = "verified" if status == "PASS" else ("integrity failure" if status == "FAIL" else "not assessed")
                out.execute("INSERT INTO metar_integrity VALUES(?,?,?,?,?,?)",
                            (checked_at, status, acq_count, report_count, blob_count, summary))
            acquisition_count = source.execute("SELECT count(*) FROM acquisition").fetchone()[0]
            out.execute("INSERT INTO analytics_publication VALUES(?,?,?)", (_now(), len(report_rows), acquisition_count))
            out.commit()
            if out.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                raise sqlite3.DatabaseError("analytics integrity_check failed")
            out.execute("PRAGMA journal_mode=DELETE")
        finally:
            out.close()
        with temp_path.open("rb") as stream:
            os.fsync(stream.fileno())
        os.chmod(temp_path, 0o640)
        # An existing target is replaced only after the entire staging DB has
        # committed and passed integrity validation.
        os.replace(temp_path, target_database)
        temp_path = None
        dir_fd = os.open(target_database.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(dir_fd)
        finally:
            os.close(dir_fd)
        return {"status": "PASS", "reports": len(report_rows), "acquisitions": acquisition_count,
                "published_at_utc": _now(), "target": str(target_database)}
    finally:
        source.close()
        if temp_path is not None:
            temp_path.unlink(missing_ok=True)

