#!/usr/bin/env python3
"""Read-only empirical quality assessment over the sanitized analytics DB.

This emits aggregate statistics and no individual samples, source timestamps,
payload digests, or acquisition IDs. Statistics do not validate measurement
units, source intervals, or station representativeness.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import math
import statistics
import sqlite3
from collections import defaultdict
from pathlib import Path
from zoneinfo import ZoneInfo

from mcv001_timestamp_audit import audit as timestamp_audit

FIELDS = (
    "CO", "O3", "SO2", "NO2", "NO", "PM2.5", "PM10", "soot", "noise",
    "temperature", "humidity", "pressure", "wind_speed", "wind_direction",
)
STATION_LABELS = {"bl-borik": "Borik", "bl-centar": "Centar", "bl-paprikovac": "Paprikovac"}
UTC = dt.timezone.utc
SARAJEVO = ZoneInfo("Europe/Sarajevo")


def percentile(values: list[float], p: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    position = (len(ordered) - 1) * p
    lower, upper = math.floor(position), math.ceil(position)
    if lower == upper:
        return ordered[lower]
    fraction = position - lower
    return ordered[lower] * (1 - fraction) + ordered[upper] * fraction


def distribution(values: list[float]) -> dict:
    if not values:
        return {"n": 0, "min": None, "max": None, "mean": None, "median": None,
                "sample_sd": None, "p10": None, "p25": None, "p50": None,
                "p75": None, "p90": None, "p95": None}
    ordered = sorted(values)
    return {
        "n": len(ordered), "min": ordered[0], "max": ordered[-1],
        "mean": statistics.fmean(ordered), "median": statistics.median(ordered),
        "sample_sd": statistics.stdev(ordered) if len(ordered) > 1 else None,
        "p10": percentile(ordered, .10), "p25": percentile(ordered, .25),
        "p50": percentile(ordered, .50), "p75": percentile(ordered, .75),
        "p90": percentile(ordered, .90), "p95": percentile(ordered, .95),
    }


def parse_source_time(value: str | None) -> dt.datetime | None:
    try:
        return dt.datetime.strptime(value, "%d-%m-%Y %H:%M:%S")
    except (TypeError, ValueError):
        return None


def parse_utc(value: str | None) -> dt.datetime | None:
    try:
        return dt.datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(UTC)
    except (AttributeError, TypeError, ValueError):
        return None


def temporal_summary(values: list[float]) -> dict:
    positive = [value for value in values if value > 0]
    return {
        "positive_interval_count": len(positive),
        "median_seconds": statistics.median(positive) if positive else None,
        "p90_seconds": percentile(positive, .90),
        "min_seconds": min(positive) if positive else None,
        "max_seconds": max(positive) if positive else None,
    }


def candidate_outliers(values: list[float]) -> dict:
    if len(values) < 4:
        return {"status": "INSUFFICIENT_N", "iqr_fence_count": 0, "modified_z_count": 0}
    q1, q3 = percentile(values, .25), percentile(values, .75)
    spread = q3 - q1
    iqr_count = sum(value < q1 - 1.5 * spread or value > q3 + 1.5 * spread for value in values)
    median = statistics.median(values)
    mad = statistics.median(abs(value - median) for value in values)
    robust_scores = [abs(.6745 * (value - median) / mad) for value in values] if mad else None
    return {
        "status": "CANDIDATE_ONLY; no values excluded" if mad else "IQR_ONLY; MAD_ZERO",
        "iqr_fence_count": iqr_count,
        "modified_z_count": sum(score > 3.5 for score in robust_scores) if robust_scores is not None else None,
    }


def pearson(left: list[float], right: list[float]) -> float | None:
    if len(left) < 3 or len(left) != len(right):
        return None
    if len(set(left)) < 2 or len(set(right)) < 2:
        return None
    left_mean, right_mean = statistics.fmean(left), statistics.fmean(right)
    numerator = sum((x - left_mean) * (y - right_mean) for x, y in zip(left, right))
    left_ss = sum((x - left_mean) ** 2 for x in left)
    right_ss = sum((y - right_mean) ** 2 for y in right)
    return numerator / math.sqrt(left_ss * right_ss)


def audit_database(path: Path) -> dict:
    resolved = path.resolve(strict=True)
    conn = sqlite3.connect(f"{resolved.as_uri()}?mode=ro", uri=True, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA query_only=ON")
    try:
        rows = [dict(row) for row in conn.execute("""
            WITH expected_field(field) AS (VALUES
              ('CO'),('O3'),('SO2'),('NO2'),('NO'),('PM2.5'),('PM10'),('soot'),('noise'),
              ('temperature'),('humidity'),('pressure'),('wind_speed'),('wind_direction'))
            SELECT r.sample_id,r.station_id,r.period,r.source_time_raw,r.source_time_local_order,
                   r.first_seen_utc,r.source_time_utc,f.field,o.raw_value,o.numeric_value,
                   mc.confirmation_status,mc.measurement_unit,mc.averaging_period
            FROM sample_revision r CROSS JOIN expected_field f
            LEFT JOIN observation o ON o.sample_id=r.sample_id AND o.field=f.field
            LEFT JOIN measurement_contract mc ON mc.station_id=r.station_id AND mc.field=f.field
            ORDER BY r.station_id,r.period,r.source_time_local_order,r.first_seen_utc,r.sample_id,f.field
        """)]
        acquisition_rows = [tuple(row) for row in conn.execute("""
            SELECT r.station_id,r.period,r.source_time_raw,r.first_seen_utc,
                   a.requested_at_utc,a.completed_at_utc
            FROM sample_revision r JOIN sample_acquisition sa USING(sample_id)
            JOIN acquisition a USING(acquisition_id)
        """)]
        integrity = conn.execute("PRAGMA integrity_check").fetchone()[0]
        table_counts = {
            "sample_revision": conn.execute("SELECT count(*) FROM sample_revision").fetchone()[0],
            "observation": conn.execute("SELECT count(*) FROM observation").fetchone()[0],
            "acquisition": conn.execute("SELECT count(*) FROM acquisition").fetchone()[0],
            "sample_acquisition_links": conn.execute("SELECT count(*) FROM sample_acquisition").fetchone()[0],
        }
    finally:
        conn.close()

    groups: dict[tuple, list[dict]] = defaultdict(list)
    source_slot_samples: dict[tuple, tuple[str, int, dict[str, dict]]] = {}
    label_latest: dict[tuple, dict[str, tuple[int, float]]] = defaultdict(dict)
    for row in rows:
        key = (row["station_id"], row["period"], row["field"])
        groups[key].append(row)
        source_slot = (row["station_id"], row["period"], row["source_time_raw"] or f"(missing)-{row['sample_id']}")
        previous = source_slot_samples.get(source_slot)
        revision_order = (row["first_seen_utc"] or "", row["sample_id"])
        if previous is None or revision_order > (previous[0], previous[1]):
            source_slot_samples[source_slot] = (revision_order[0], revision_order[1], {})
        source_slot_samples[source_slot][2][row["field"]] = row
        if row["numeric_value"] is not None and row["source_time_raw"] is not None:
            sample_key = (row["period"], row["field"], row["source_time_raw"])
            current = label_latest[sample_key].get(row["station_id"])
            if current is None or row["sample_id"] >= current[0]:
                label_latest[sample_key][row["station_id"]] = (row["sample_id"], row["numeric_value"])

    # Keep the latest observed revision for each source timestamp slot. This
    # prevents repeated HTTP acquisition of an unchanged source slot from
    # inflating the distribution or adjacent-value repeat rate.
    field_assessments = []
    for (station_id, period, field), records in sorted(groups.items()):
        latest_by_slot: dict[str, dict] = {}
        for row in records:
            source_slot = row["source_time_raw"] or f"(missing-source-time)-{row['sample_id']}"
            old = latest_by_slot.get(source_slot)
            if old is None or (row["first_seen_utc"] or "", row["sample_id"]) > (old["first_seen_utc"] or "", old["sample_id"]):
                latest_by_slot[source_slot] = row
        slot_records = list(latest_by_slot.values())
        numeric = [float(row["numeric_value"]) for row in slot_records if row["numeric_value"] is not None]
        valid_records = [row for row in slot_records if row["numeric_value"] is not None]
        valid_records.sort(key=lambda row: (row["source_time_local_order"] or "~",
                                            row["first_seen_utc"] or "", row["sample_id"]))
        repeats = 0
        longest_repeat_run = 0
        current_run = 0
        for previous, current in zip(valid_records, valid_records[1:]):
            if current["numeric_value"] == previous["numeric_value"]:
                repeats += 1
                current_run += 1
                longest_repeat_run = max(longest_repeat_run, current_run + 1)
            else:
                current_run = 0
        source_times = sorted({row["source_time_local_order"] for row in slot_records if row["source_time_local_order"]})
        parsed_times = []
        for value in source_times:
            try:
                parsed_times.append(dt.datetime.strptime(value, "%Y-%m-%d %H:%M:%S"))
            except (TypeError, ValueError):
                continue
        intervals = [(right - left).total_seconds() for left, right in zip(parsed_times, parsed_times[1:])]
        missing_count = sum(row["raw_value"] is None or row["raw_value"] == "" for row in slot_records)
        invalid_nonempty = sum(row["raw_value"] not in (None, "") and row["numeric_value"] is None for row in slot_records)
        contract = records[0] if records else {}
        field_assessments.append({
            "station_id": station_id,
            "station_label": STATION_LABELS.get(station_id, station_id),
            "period_slot": period,
            "field": field,
            "contract_status": contract.get("confirmation_status"),
            "contract_unit": contract.get("measurement_unit"),
            "contract_averaging_period": contract.get("averaging_period"),
            "unit_interpretation": "not inferred from numeric values",
            "source_slots": len(slot_records),
            "acquired_revisions": len(records),
            "source_slot_deduplication_removed_revisions": len(records) - len(slot_records),
            "missing_count": missing_count,
            "missing_percent": 100 * missing_count / len(slot_records) if slot_records else None,
            "invalid_nonempty_count": invalid_nonempty,
            "zero_count": sum(value == 0 for value in numeric),
            "zero_percent_of_numeric": 100 * sum(value == 0 for value in numeric) / len(numeric) if numeric else None,
            "distribution": distribution(numeric),
            "repeated_value_count": repeats,
            "repeat_percent_of_adjacent_valid_pairs": 100 * repeats / (len(valid_records) - 1) if len(valid_records) > 1 else None,
            "unique_numeric_values": len(set(numeric)),
            "longest_adjacent_repeat_run": longest_repeat_run,
            "source_timestamp_update_interval_seconds": temporal_summary(intervals),
            "potential_anomalies": candidate_outliers(numeric),
        })

    correlations = []
    by_period_field: dict[tuple, dict[str, dict[str, float]]] = defaultdict(lambda: defaultdict(dict))
    for (period, field, source_label), station_values in label_latest.items():
        for station_id, (_, value) in station_values.items():
            by_period_field[(period, field)][station_id][source_label] = value
    station_ids = list(STATION_LABELS)
    for (period, field), by_station in sorted(by_period_field.items()):
        for left_index, left_station in enumerate(station_ids):
            for right_station in station_ids[left_index + 1:]:
                common = sorted(set(by_station.get(left_station, {})) & set(by_station.get(right_station, {})))
                left_values = [by_station[left_station][label] for label in common]
                right_values = [by_station[right_station][label] for label in common]
                differences = [left - right for left, right in zip(left_values, right_values)]
                correlations.append({
                    "period_slot": period, "field": field,
                    "station_a": left_station, "station_b": right_station,
                    "exact_source_label_pairs": len(common),
                    "pearson_r": pearson(left_values, right_values),
                    "mean_a_minus_b_raw_units": statistics.fmean(differences) if differences else None,
                    "median_a_minus_b_raw_units": statistics.median(differences) if differences else None,
                    "interpretation": "exploratory only; source timezone and field comparability unconfirmed",
                })

    wind_zero = []
    for (station_id, period, _source_slot), (_first_seen, _sample_id, fields) in source_slot_samples.items():
        speed = fields.get("wind_speed", {}).get("numeric_value")
        direction = fields.get("wind_direction", {}).get("numeric_value")
        if speed == 0:
            wind_zero.append((station_id, period, direction))
    wind_zero_summary = []
    for station_id in STATION_LABELS:
        for period in ("current", "previous_hour", "previous_day"):
            directions = [direction for station, slot, direction in wind_zero
                          if station == station_id and slot == period and direction is not None]
            zero_count = sum(station == station_id and slot == period for station, slot, _ in wind_zero)
            wind_zero_summary.append({
                "station_id": station_id, "period_slot": period,
                "zero_speed_observations": zero_count,
                "with_numeric_direction": len(directions),
                "direction_distribution_raw_units": distribution([float(x) for x in directions]),
                "wind_unit_and_direction_convention": "unconfirmed",
            })

    delay_groups = defaultdict(lambda: {"utc_assumption": [], "sarajevo_assumption": []})
    for station_id, period, source_raw, first_raw, requested_raw, completed_raw in acquisition_rows:
        source = parse_source_time(source_raw)
        first, requested, completed = parse_utc(first_raw), parse_utc(requested_raw), parse_utc(completed_raw)
        if source is None:
            continue
        sarajevo_aware = source.replace(tzinfo=SARAJEVO, fold=0)
        roundtrip = sarajevo_aware.astimezone(UTC).astimezone(SARAJEVO).replace(tzinfo=None)
        source_sarajevo = sarajevo_aware.astimezone(UTC) if roundtrip == source else None
        source_utc_assumed = source.replace(tzinfo=UTC)
        for name, stamp in (("first_seen", first), ("requested", requested), ("completed", completed)):
            if stamp is None:
                continue
            group = delay_groups[(station_id, period, name)]
            group["utc_assumption"].append((stamp - source_utc_assumed).total_seconds())
            if source_sarajevo is not None:
                group["sarajevo_assumption"].append((stamp - source_sarajevo).total_seconds())

    delay_summary = []
    for (station_id, period, event), values in sorted(delay_groups.items()):
        delay_summary.append({
            "station_id": station_id, "period_slot": period, "event": event,
            "n": len(values["utc_assumption"]),
            "delta_if_source_label_is_utc_seconds": distribution(values["utc_assumption"]),
            "delta_if_source_label_is_sarajevo_seconds": distribution(values["sarajevo_assumption"]),
            "interpretation": "hypothesis comparison only; not timezone confirmation",
        })

    period_comparison = []
    for field in FIELDS:
        for period in ("current", "previous_hour", "previous_day"):
            selected = [item for item in field_assessments if item["field"] == field and item["period_slot"] == period]
            period_comparison.append({
                "field": field, "period_slot": period,
                "station_rows": len(selected),
                "numeric_observations": sum(item["distribution"]["n"] for item in selected),
                "mean_of_station_raw_means": statistics.fmean(item["distribution"]["mean"] for item in selected if item["distribution"]["mean"] is not None) if any(item["distribution"]["mean"] is not None for item in selected) else None,
                "station_medians_raw": [item["distribution"]["median"] for item in selected],
                "repeat_counts": [item["repeated_value_count"] for item in selected],
                "unit_or_period_inference": "none; these are feed slot labels only",
            })

    return {
        "report": "MCV-002 empirical data quality assessment",
        "database": "sanitized read-only analytics snapshot",
        "sqlite_integrity_check": integrity,
        "table_counts": table_counts,
        "station_labels": STATION_LABELS,
        "period_slot_names_are_parser_labels_not_validated_averaging_definitions": True,
        "units_inferred_from_numeric_ranges": False,
        "field_assessment": field_assessments,
        "cross_station_same_source_label_pairs": correlations,
        "wind_direction_during_zero_speed": wind_zero_summary,
        "source_label_to_first_seen_or_acquisition_delay_hypotheses": delay_summary,
        "period_slot_comparison": period_comparison,
        "mcv001_timestamp_audit": timestamp_audit(resolved),
        "evidence_boundary": "Empirical diagnostics only. No measurement contract is promoted and no observations are changed.",
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, required=True,
                        help="read-only sanitized analytics.sqlite3 path")
    args = parser.parse_args()
    print(json.dumps(audit_database(args.db), indent=2, sort_keys=True, allow_nan=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
