#!/usr/bin/env python3
"""Read-only summary for a bounded LQBK METAR trial."""
from __future__ import annotations

import argparse
import datetime as dt
import json
import sqlite3
import sys
from pathlib import Path
from urllib.parse import quote

SCRIPT_DIR = Path(__file__).resolve().parent
for candidate in (SCRIPT_DIR / "src", SCRIPT_DIR.parent / "src"):
    if candidate.is_dir():
        sys.path.insert(0, str(candidate))
        break

from cfi_aqm_sources.reference_store import ReferenceStore


def _readonly(path: Path) -> sqlite3.Connection:
    return sqlite3.connect(f"file:{quote(str(path.absolute()), safe='/')}?mode=ro", uri=True, timeout=10)


def summarize(root: Path, gate_path: Path, trial_start: str | None, trial_end: str | None) -> dict[str, object]:
    integrity = ReferenceStore.verify_readonly(root)
    database = root / "reference.sqlite3"
    result: dict[str, object] = {
        "status": integrity["status"], "integrity_detail": integrity["detail"],
        "raw_integrity": integrity["status"], "raw_blob_count": integrity["raw_blobs"],
        "trial_start_utc": trial_start,
        "trial_end_utc": trial_end, "acquisitions_total": None,
        "successful_acquisitions": None, "failed_acquisitions": None,
        "http_requests": None, "unique_reports": None, "observation_slots": None,
        "report_revisions": None, "corrected_reports": None,
        "source_observation_coverage_utc": None, "acquisition_coverage_utc": None,
        "request_gate_total": None, "request_gate_max_per_utc_day": None,
        "request_gate_status": "NOT_ASSESSED",
    }
    if integrity["status"] != "PASS":
        return result
    start_value = dt.datetime.fromisoformat(trial_start.replace("Z", "+00:00")).astimezone(dt.timezone.utc).isoformat() if trial_start else None
    end_value = dt.datetime.fromisoformat(trial_end.replace("Z", "+00:00")).astimezone(dt.timezone.utc).isoformat() if trial_end else None
    acquisition_where = []
    acquisition_params: list[str] = []
    if start_value:
        acquisition_where.append("requested_at_utc>=?")
        acquisition_params.append(start_value)
    if end_value:
        acquisition_where.append("requested_at_utc<?")
        acquisition_params.append(end_value)
    acquisition_filter = " WHERE " + " AND ".join(acquisition_where) if acquisition_where else ""
    con = _readonly(database)
    try:
        con.execute("PRAGMA query_only=ON")
        total, success, failed, http_count, min_acq, max_acq = con.execute("""
          SELECT count(*), sum(CASE WHEN http_status IN (200,204) THEN 1 ELSE 0 END),
                 sum(CASE WHEN http_status IS NULL OR http_status NOT IN (200,204) THEN 1 ELSE 0 END),
                 sum(CASE WHEN http_status IS NOT NULL THEN 1 ELSE 0 END),
                 min(requested_at_utc), max(completed_at_utc) FROM acquisition
        """ + acquisition_filter, acquisition_params).fetchone()
        report_sql = """SELECT DISTINCT r.report_id,r.station_id,r.observation_epoch,r.observation_time_utc,r.raw_report
          FROM metar_report r JOIN metar_report_acquisition ra USING(report_id)
          JOIN acquisition a ON a.acquisition_id=ra.acquisition_id""" + acquisition_filter.replace("requested_at_utc", "a.requested_at_utc")
        report_rows = con.execute(report_sql, acquisition_params).fetchall()
    finally:
        con.close()
    slot_counts: dict[tuple[str, int], int] = {}
    for _, station_id, epoch, _source_time, _raw in report_rows:
        key = (station_id, epoch)
        slot_counts[key] = slot_counts.get(key, 0) + 1
    slots = len(slot_counts)
    reports = (len(report_rows), min((row[3] for row in report_rows), default=None),
               max((row[3] for row in report_rows), default=None))
    revisions = sum(count - 1 for count in slot_counts.values())
    corrected = sum(1 for row in report_rows if " COR " in f" {row[4]} ")
    result.update({
        "acquisitions_total": total,
        "successful_acquisitions": success or 0,
        "failed_acquisitions": failed or 0,
        "http_requests": http_count or 0,
        "unique_reports": reports[0],
        "observation_slots": slots,
        "report_revisions": revisions,
        "corrected_reports": corrected,
        "source_observation_coverage_utc": {"first": reports[1], "last": reports[2]},
        "acquisition_coverage_utc": {"first_request": min_acq, "last_completion": max_acq},
    })
    try:
        gate = _readonly(gate_path)
        try:
            gate.execute("PRAGMA query_only=ON")
            gate_where = ["source_id='aviationweather-metar'"]
            gate_params: list[str] = []
            if start_value:
                gate_where.append("requested_at_utc>=?")
                gate_params.append(start_value)
            if end_value:
                gate_where.append("requested_at_utc<?")
                gate_params.append(end_value)
            total_gate, max_day = gate.execute("""SELECT coalesce(sum(calls),0),coalesce(max(calls),0) FROM
              (SELECT count(*) AS calls FROM metar_request WHERE """ + " AND ".join(gate_where) +
              " GROUP BY substr(requested_at_utc,1,10))", gate_params).fetchone()
        finally:
            gate.close()
        result.update({"request_gate_total": total_gate, "request_gate_max_per_utc_day": max_day,
                       "request_gate_status": "PASS" if max_day <= 96 else "FAIL"})
    except sqlite3.Error as exc:
        result["request_gate_status"] = f"NOT_ASSESSED:{type(exc).__name__}"
    except OSError as exc:
        result["request_gate_status"] = f"NOT_ASSESSED:{type(exc).__name__}"
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path("/var/lib/cfi-aqm-meteo"))
    parser.add_argument("--gate", type=Path)
    parser.add_argument("--config", type=Path, default=Path("/etc/cfi-aqm-meteo/config.json"))
    parser.add_argument("--trial-start-utc")
    parser.add_argument("--trial-end-utc")
    args = parser.parse_args(argv)
    gate = args.gate or args.root / "request-gate.sqlite3"
    try:
        start, end = args.trial_start_utc, args.trial_end_utc
        if args.config.is_file():
            config = json.loads(args.config.read_text(encoding="utf-8"))
            start = start or config.get("trial_started_at_utc")
            end = end or config.get("trial_expires_at_utc")
        result = summarize(args.root, gate, start, end)
    except (OSError, sqlite3.Error) as exc:
        print(json.dumps({"status": "FAIL", "detail": f"{type(exc).__name__}:{exc}"}, sort_keys=True))
        return 2
    print(json.dumps(result, sort_keys=True))
    return 0 if result["status"] == "PASS" and result["request_gate_status"] == "PASS" else 2


if __name__ == "__main__":
    raise SystemExit(main())
