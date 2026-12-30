#!/usr/bin/env python3
"""Publish a sanitized, read-only Grafana SQLite snapshot from the collector DB."""
from __future__ import annotations

import argparse
import csv
import hashlib
import os
import shutil
import sqlite3
import tempfile
import datetime as dt
from pathlib import Path
from zoneinfo import ZoneInfo

RAW_PENDING_GRACE_SECONDS = 600


SCHEMA = """
CREATE TABLE acquisition(acquisition_id TEXT PRIMARY KEY, source_id TEXT NOT NULL,
 requested_at_utc TEXT NOT NULL, completed_at_utc TEXT NOT NULL, http_status INTEGER,
 validation_status TEXT NOT NULL, collector_version TEXT NOT NULL);
CREATE TABLE sample_revision(sample_id INTEGER PRIMARY KEY, station_id TEXT NOT NULL,
 period TEXT NOT NULL, source_time_raw TEXT, payload_digest TEXT NOT NULL,
 parser_version TEXT NOT NULL, first_seen_utc TEXT NOT NULL,
 source_time_utc TEXT, source_time_status TEXT NOT NULL);
CREATE TABLE observation(sample_id INTEGER NOT NULL, field TEXT NOT NULL,
 raw_value TEXT, numeric_value REAL, unit TEXT, PRIMARY KEY(sample_id,field));
CREATE TABLE sample_acquisition(sample_id INTEGER NOT NULL, acquisition_id TEXT NOT NULL,
 PRIMARY KEY(sample_id,acquisition_id));
CREATE TABLE monitor_status(key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE measurement_contract(
 station_id TEXT NOT NULL, station_label TEXT NOT NULL, field TEXT NOT NULL,
 measurement_unit TEXT, averaging_period TEXT, confirmation_status TEXT NOT NULL,
 supporting_source_reference TEXT NOT NULL, verification_date TEXT NOT NULL,
 notes TEXT NOT NULL, PRIMARY KEY(station_id,field));
"""

CONTRACT_PATH = Path(__file__).with_name("measurement-contract-v0.2.csv")
CONTRACT_STATUSES = {"CONFIRMED", "UNCONFIRMED", "CONFLICTING", "NOT AVAILABLE"}


def classify_source_time(value):
    try:
        local = dt.datetime.strptime(value, "%d-%m-%Y %H:%M:%S")
    except (TypeError, ValueError):
        return None, "unparsed"
    zone = ZoneInfo("Europe/Sarajevo")
    candidates = []
    for fold in (0, 1):
        aware = local.replace(tzinfo=zone, fold=fold)
        if aware.astimezone(dt.timezone.utc).astimezone(zone).replace(tzinfo=None) == local:
            stamp = aware.astimezone(dt.timezone.utc).isoformat(timespec="seconds")
            if stamp not in candidates:
                candidates.append(stamp)
    if not candidates:
        return None, "nonexistent_local_time"
    if len(candidates) > 1:
        return None, "ambiguous_local_time"
    return candidates[0], "unambiguous_local_time"


def load_measurement_contract(path: Path = CONTRACT_PATH):
    rows = []
    with path.open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        required = {"station_id", "station_label", "source_field", "measurement_unit", "averaging_period", "confirmation_status", "supporting_source_reference", "verification_date", "notes"}
        if set(reader.fieldnames or ()) != required:
            raise ValueError("measurement contract columns do not match the v0.2 schema")
        for row in reader:
            status = row["confirmation_status"]
            unit = row["measurement_unit"] or None
            period = row["averaging_period"] or None
            if status not in CONTRACT_STATUSES:
                raise ValueError(f"invalid measurement contract status: {status}")
            if status == "CONFIRMED" and (unit is None or period is None):
                raise ValueError("a CONFIRMED contract requires both a unit and averaging period")
            rows.append((row["station_id"], row["station_label"], row["source_field"],
                         unit, period,
                         status, row["supporting_source_reference"], row["verification_date"], row["notes"]))
    if len({(row[0], row[2]) for row in rows}) != len(rows):
        raise ValueError("duplicate station/field in measurement contract")
    return rows


def sync(source: Path, target: Path, data: Path | None = None, contract_path: Path | None = None) -> dict:
    source = source.resolve(strict=True)
    target = target.absolute()
    target_resolved = target.resolve() if target.exists() else target
    if source == target_resolved:
        raise ValueError("analytics target must be separate from the source database")
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix=f".{target.name}.", suffix=".tmp", dir=target.parent)
    os.close(fd)
    temp = Path(name)
    try:
        src = sqlite3.connect(f"file:{source}?mode=ro", uri=True, timeout=30)
        try:
            snapshot = sqlite3.connect(":memory:")
            src.backup(snapshot)
            dst = sqlite3.connect(temp)
            try:
                dst.executescript(SCHEMA)
                contract_rows = load_measurement_contract(contract_path or CONTRACT_PATH)
                dst.executemany("INSERT INTO measurement_contract VALUES(?,?,?,?,?,?,?,?,?)", contract_rows)
                for table, columns in (
                    ("acquisition", "acquisition_id,source_id,requested_at_utc,completed_at_utc,http_status,validation_status,collector_version"),
                    ("observation", "sample_id,field,raw_value,numeric_value,unit"),
                    ("sample_acquisition", "sample_id,acquisition_id"),
                ):
                    rows = snapshot.execute(f"SELECT {columns} FROM {table}").fetchall()
                    placeholders = ",".join("?" for _ in columns.split(","))
                    dst.executemany(f"INSERT INTO {table} VALUES({placeholders})", rows)
                revisions = snapshot.execute("SELECT sample_id,station_id,period,source_time_raw,payload_digest,parser_version,first_seen_utc FROM sample_revision").fetchall()
                dst.executemany("INSERT INTO sample_revision VALUES(?,?,?,?,?,?,?,?,?)", [
                    (*row, *classify_source_time(row[3])) for row in revisions
                ])
                dst.execute("CREATE INDEX sample_station_period ON sample_revision(station_id,period)")
                dst.execute("CREATE INDEX acquisition_completed ON acquisition(completed_at_utc)")
                successful, failed = dst.execute("SELECT sum(validation_status='valid'),sum(validation_status!='valid') FROM acquisition").fetchone()
                latest = dst.execute("SELECT max(completed_at_utc) FROM acquisition WHERE validation_status='valid'").fetchone()[0]
                usage = shutil.disk_usage(data or source.parent)
                raw_count, raw_errors, raw_pending = 0, 0, 0
                if data is not None:
                    expected = {rel: digest for digest, rel in snapshot.execute("SELECT sha256,raw_path FROM acquisition WHERE raw_path IS NOT NULL")}
                    found = set()
                    raw_root = data / "raw"
                    for path in raw_root.rglob("*.json") if raw_root.exists() else ():
                        raw_count += 1
                        rel = str(path.relative_to(data))
                        found.add(rel)
                        try:
                            if path.is_symlink() or not path.is_file():
                                raw_errors += 1
                                continue
                            digest = hashlib.sha256(path.read_bytes()).hexdigest()
                            if digest != path.stem or (rel in expected and digest != expected[rel]):
                                raw_errors += 1
                            elif rel not in expected:
                                age = dt.datetime.now().timestamp() - path.stat().st_mtime
                                if age < RAW_PENDING_GRACE_SECONDS:
                                    raw_pending += 1
                                else:
                                    raw_errors += 1
                        except OSError:
                            raw_errors += 1
                    raw_errors += len(set(expected) - found)
                status = {
                    "sync_completed_at_utc": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
                    "acquisition_success_count": str(successful or 0),
                    "acquisition_failure_count": str(failed or 0),
                    "last_success_utc": latest or "",
                    "unique_sample_revisions": str(len(revisions)),
                    "observation_links": str(dst.execute("SELECT count(*) FROM sample_acquisition").fetchone()[0]),
                    "repeated_acquisition_links": str(dst.execute("SELECT count(*) FROM (SELECT sample_id FROM sample_acquisition GROUP BY sample_id HAVING count(*)>1)").fetchone()[0]),
                    "raw_blob_count": str(raw_count),
                    "raw_integrity_errors": str(raw_errors),
                    "raw_pending_unreferenced": str(raw_pending),
                    "disk_free_bytes": str(usage.free),
                    "disk_total_bytes": str(usage.total),
                    "measurement_contract_confirmed": str(sum(row[5] == "CONFIRMED" for row in contract_rows)),
                    "measurement_contract_unconfirmed": str(sum(row[5] == "UNCONFIRMED" for row in contract_rows)),
                    "measurement_contract_conflicting": str(sum(row[5] == "CONFLICTING" for row in contract_rows)),
                }
                dst.executemany("INSERT INTO monitor_status VALUES(?,?)", status.items())
                counts = {"acquisition": dst.execute("SELECT count(*) FROM acquisition").fetchone()[0],
                          "sample_revision": dst.execute("SELECT count(*) FROM sample_revision").fetchone()[0],
                          "observation": dst.execute("SELECT count(*) FROM observation").fetchone()[0],
                          "sample_acquisition": dst.execute("SELECT count(*) FROM sample_acquisition").fetchone()[0]}
                dst.commit()
                if dst.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                    raise RuntimeError("analytics snapshot integrity_check failed")
            finally:
                dst.close()
                snapshot.close()
        finally:
            src.close()
        os.chmod(temp, 0o640)
        with temp.open("rb") as f:
            os.fsync(f.fileno())
        os.replace(temp, target)
        dfd = os.open(target.parent, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
        try:
            os.fsync(dfd)
        finally:
            os.close(dfd)
        return {"ok": True, "counts": counts, "target": str(target)}
    finally:
        try:
            temp.unlink()
        except FileNotFoundError:
            pass


def main(argv=None):
    p = argparse.ArgumentParser()
    p.add_argument("--source", type=Path, required=True)
    p.add_argument("--target", type=Path, required=True)
    p.add_argument("--data", type=Path)
    a = p.parse_args(argv)
    print(sync(a.source, a.target, a.data))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
