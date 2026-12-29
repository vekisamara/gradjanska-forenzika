#!/usr/bin/env python3
"""Read-only preflight for the collector database and complete RAW archive."""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import shutil
import sqlite3
import sys
import time
from pathlib import Path

RAW_PENDING_GRACE_SECONDS = 600


def inspect(data: Path) -> dict:
    data = data.resolve(strict=True)
    source = data / "aqm.sqlite3"
    c = sqlite3.connect(f"file:{source}?mode=ro", uri=True, timeout=10)
    errors = []
    try:
        integrity = c.execute("PRAGMA integrity_check").fetchone()[0]
        acquisitions = c.execute("SELECT count(*),sum(validation_status='valid'),sum(validation_status!='valid'),max(completed_at_utc) FROM acquisition").fetchone()
        stations = {row[0]: row[1] for row in c.execute("SELECT station_id,count(*) FROM sample_revision GROUP BY station_id")}
        refs = {rel: digest for digest, rel in c.execute("SELECT DISTINCT sha256,raw_path FROM acquisition WHERE raw_path IS NOT NULL")}
    finally:
        c.close()
    if integrity != "ok":
        errors.append("sqlite_integrity_check_failed")
    raw_root = data / "raw"
    found = set()
    checked = 0
    pending = 0
    if raw_root.exists():
        for p in raw_root.rglob("*.json"):
            checked += 1
            rel = str(p.relative_to(data))
            found.add(rel)
            if p.is_symlink() or not p.is_file():
                errors.append("raw_not_regular_file")
                continue
            digest = hashlib.sha256(p.read_bytes()).hexdigest()
            if digest != p.stem:
                errors.append("raw_hash_or_reference_mismatch")
            elif rel not in refs:
                if time.time() - p.stat().st_mtime < RAW_PENDING_GRACE_SECONDS:
                    pending += 1
                else:
                    errors.append("unreferenced_raw_blob")
            elif digest != refs[rel]:
                errors.append("raw_hash_or_reference_mismatch")
    errors.extend(["missing_raw_blob"] * len(set(refs) - found))
    usage = shutil.disk_usage(data)
    return {
        "ok": integrity == "ok" and not errors,
        "sqlite_integrity": integrity,
        "acquisition_count": acquisitions[0] or 0,
        "successful_acquisitions": acquisitions[1] or 0,
        "failed_acquisitions": acquisitions[2] or 0,
        "latest_acquisition_utc": acquisitions[3],
        "sample_revision_counts_by_station": stations,
        "raw_files_checked": checked,
        "raw_references": len(refs),
        "raw_pending_unreferenced": pending,
        "raw_errors": len(errors),
        "disk_free_bytes": usage.free,
        "checked_at_utc": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
    }


def main(argv=None):
    p = argparse.ArgumentParser()
    p.add_argument("--data", type=Path, required=True)
    a = p.parse_args(argv)
    result = inspect(a.data)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
