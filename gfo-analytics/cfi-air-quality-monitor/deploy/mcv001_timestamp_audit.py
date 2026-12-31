#!/usr/bin/env python3
"""Read-only aggregate check of source-label/first-seen timestamp relationships."""
from __future__ import annotations

import argparse
import datetime as dt
import json
import statistics
import sqlite3
from collections import defaultdict
from pathlib import Path
from zoneinfo import ZoneInfo

UTC = dt.timezone.utc
SARajevo = ZoneInfo("Europe/Sarajevo")


def audit(path: Path) -> dict:
    resolved = path.resolve(strict=True)
    conn = sqlite3.connect(f"{resolved.as_uri()}?mode=ro", uri=True, timeout=10)
    conn.execute("PRAGMA query_only=ON")
    try:
        rows = conn.execute(
            "SELECT period,source_time_raw,first_seen_utc FROM sample_revision "
            "WHERE source_time_raw IS NOT NULL"
        ).fetchall()
    finally:
        conn.close()

    stats = defaultdict(lambda: {"rows": 0, "parseable": 0, "unparsed": 0,
                                 "ambiguous_sarajevo": 0, "nonexistent_sarajevo": 0,
                                 "delta_raw_assumed_utc_seconds": [],
                                 "delta_assuming_sarajevo_seconds": []})
    for period, raw, first_seen in rows:
        group = stats[period]
        group["rows"] += 1
        try:
            wall = dt.datetime.strptime(raw, "%d-%m-%Y %H:%M:%S")
            first = dt.datetime.fromisoformat(first_seen.replace("Z", "+00:00")).astimezone(UTC)
        except (TypeError, ValueError):
            group["unparsed"] += 1
            continue
        group["parseable"] += 1
        fold0 = wall.replace(tzinfo=SARajevo, fold=0)
        fold1 = wall.replace(tzinfo=SARajevo, fold=1)
        valid_folds = []
        for candidate in (fold0, fold1):
            round_trip = candidate.astimezone(UTC).astimezone(SARajevo).replace(tzinfo=None)
            if round_trip == wall:
                valid_folds.append(candidate)
        if not valid_folds:
            group["nonexistent_sarajevo"] += 1
        elif len({candidate.utcoffset() for candidate in valid_folds}) > 1:
            group["ambiguous_sarajevo"] += 1
        raw_as_utc = wall.replace(tzinfo=UTC)
        group["delta_raw_assumed_utc_seconds"].append((first - raw_as_utc).total_seconds())
        if valid_folds:
            group["delta_assuming_sarajevo_seconds"].append(
                (first - valid_folds[0].astimezone(UTC)).total_seconds()
            )

    def summarize(values: list[float]) -> dict:
        if not values:
            return {"n": 0, "median_seconds": None, "p10_seconds": None,
                    "p90_seconds": None, "between_0_and_600_seconds": 0}
        ordered = sorted(values)
        return {
            "n": len(ordered),
            "median_seconds": round(statistics.median(ordered), 1),
            "p10_seconds": round(ordered[int(0.1 * (len(ordered) - 1))], 1),
            "p90_seconds": round(ordered[int(0.9 * (len(ordered) - 1))], 1),
            "between_0_and_600_seconds": sum(0 <= value <= 600 for value in ordered),
        }

    result = {}
    for period, values in sorted(stats.items()):
        result[period] = {
            "rows": values["rows"], "parseable": values["parseable"],
            "unparsed": values["unparsed"],
            "ambiguous_if_sarajevo": values["ambiguous_sarajevo"],
            "nonexistent_if_sarajevo": values["nonexistent_sarajevo"],
            "delta_if_source_label_is_utc": summarize(values["delta_raw_assumed_utc_seconds"]),
            "delta_if_source_label_is_europe_sarajevo": summarize(values["delta_assuming_sarajevo_seconds"]),
        }
    return {
        "database_access": "read-only; aggregate counts and latency summaries only",
        "timezone_tests_are_hypotheses": True,
        "periods": result,
        "interpretation": "Correlation cannot confirm the source timezone or DST rule; operator evidence is still required.",
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--db", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(audit(args.db), indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
