"""Deterministic, evidence-gated calculations for the VIZ-003 overview.

Dashboard SQL deliberately does not derive results from unconfirmed source
contracts. These helpers define and test the rules for a future validated input.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from math import atan2, cos, degrees, hypot, radians, sin
from typing import Iterable

STATIONS = ("bl-borik", "bl-centar", "bl-paprikovac")
EAQI_BANDS = {
    "PM2.5": (5, 15, 50, 90, 140),
    "PM10": (15, 45, 120, 195, 270),
    "O3": (60, 100, 120, 160, 180),
    "NO2": (10, 25, 60, 100, 150),
    "SO2": (20, 40, 125, 190, 275),
}
EAQI_CATEGORIES = ("Good", "Fair", "Moderate", "Poor", "Very poor", "Extremely poor")


@dataclass(frozen=True)
class Observation:
    sample_id: int
    station_id: str
    field: str
    value: float | None
    source_time_utc: datetime | None
    unit: str | None
    averaging_period: str | None
    confirmation_status: str
    valid: bool = True


def deduplicate_observations(rows: Iterable[Observation]) -> list[Observation]:
    """Keep one observation per accepted revision identity and field."""
    unique: dict[tuple[int, str], Observation] = {}
    for row in rows:
        unique.setdefault((row.sample_id, row.field), row)
    return list(unique.values())


def scalar_aggregate(
    rows: Iterable[Observation], *, field: str, now: datetime,
    max_age: timedelta, unit: str, averaging_period: str,
) -> dict:
    eligible = {}
    for row in deduplicate_observations(rows):
        timestamp = row.source_time_utc
        if (row.field != field or row.station_id not in STATIONS or row.value is None
                or not row.valid or row.confirmation_status != "CONFIRMED"
                or row.unit != unit or row.averaging_period != averaging_period
                or timestamp is None or timestamp.tzinfo is None):
            continue
        age = now.astimezone(timezone.utc) - timestamp.astimezone(timezone.utc)
        if timedelta(0) <= age <= max_age:
            cohort = eligible.setdefault(timestamp.astimezone(timezone.utc), {})
            previous = cohort.get(row.station_id)
            if previous is None or row.sample_id > previous.sample_id:
                cohort[row.station_id] = row
    if eligible:
        # Compare only the latest exact source-time cohort; do not silently mix
        # observations from different source intervals.
        cohort_time = max(eligible)
        cohort = eligible[cohort_time]
    else:
        cohort = {}
    values = [row.value for row in cohort.values()]
    count = len(values)
    return {
        "value": sum(values) / count if values else None,
        "station_count": count,
        "status": "single-station observation" if count == 1 else ("multi-station mean" if count > 1 else "NOT ASSESSED"),
    }


def wind_direction_average(samples: Iterable[tuple[float | None, float | None]], *, calm_speed: float = 0.0) -> float | None:
    """Vector-average meteorological FROM bearings with speed weighting.

    Direction is degrees clockwise from true north and denotes where wind comes
    from. Missing bearings and calm/invalid speeds are excluded. Near-zero
    resultant vectors are ambiguous and return None.
    """
    east = north = total = 0.0
    for direction, speed in samples:
        if direction is None or speed is None or speed <= calm_speed or speed < 0:
            continue
        if not 0 <= direction < 360:
            continue
        angle = radians(direction)
        east += speed * sin(angle)
        north += speed * cos(angle)
        total += speed
    if total == 0 or hypot(east, north) <= total * 1e-9:
        return None
    result = degrees(atan2(east, north)) % 360
    return 0.0 if result >= 360 - 1e-10 else result


def eaqi_category(pollutant: str, value: float) -> str:
    if pollutant not in EAQI_BANDS or value < 0:
        raise ValueError("unsupported pollutant or negative concentration")
    for category, upper in zip(EAQI_CATEGORIES, (*EAQI_BANDS[pollutant], float("inf"))):
        if value <= upper:
            return category
    raise AssertionError("unreachable")


def station_eaqi(
    values: dict[str, float], *, station_type: str | None,
    contracts_confirmed: bool, source_periods_confirmed: bool,
    source_time_valid: bool,
) -> dict:
    if not (contracts_confirmed and source_periods_confirmed and source_time_valid):
        return {"category": "NOT ASSESSED", "dominant_pollutant": None, "reason": "measurement contract, hourly period, or source time is unconfirmed"}
    minimum = {"traffic": {"NO2"}, "background": {"NO2", "O3"}, "industrial": {"NO2", "O3"}}
    if station_type not in minimum:
        return {"category": "NOT ASSESSED", "dominant_pollutant": None, "reason": "station classification is unconfirmed"}
    pm_present = any(values.get(pm) is not None for pm in ("PM2.5", "PM10"))
    if any(values.get(p) is None for p in minimum[station_type]) or not pm_present:
        return {"category": "NOT ASSESSED", "dominant_pollutant": None, "reason": "minimum pollutant coverage is insufficient"}
    scored = [(eaqi_category(p, v), p) for p, v in values.items() if p in EAQI_BANDS and v is not None]
    if not scored:
        return {"category": "NOT ASSESSED", "dominant_pollutant": None, "reason": "no valid index pollutant"}
    rank = {name: i for i, name in enumerate(EAQI_CATEGORIES)}
    category, dominant = max(scored, key=lambda item: rank[item[0]])
    return {"category": category, "dominant_pollutant": dominant, "reason": "station-level worst pollutant subindex"}


def consolidated_eaqi(station_results: Iterable[dict]) -> dict:
    valid = [r for r in station_results if r.get("category") in EAQI_CATEGORIES]
    if not valid:
        return {"category": "NOT ASSESSED", "station_count": 0, "scope": "CFI monitored locations; not an official city-wide AQI"}
    rank = {name: i for i, name in enumerate(EAQI_CATEGORIES)}
    return {"category": max((r["category"] for r in valid), key=rank.get), "station_count": len(valid), "scope": "CFI aggregation of monitored locations; not an official city-wide AQI"}
