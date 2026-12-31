"""Comparisons gated on explicit measurement/time/location comparability."""
from __future__ import annotations

import datetime as dt
import math
import statistics
from dataclasses import dataclass
from zoneinfo import ZoneInfo

UTC = dt.timezone.utc
LOCAL = ZoneInfo("Europe/Sarajevo")


@dataclass(frozen=True)
class SeriesPoint:
    source_id: str
    station_id: str
    field: str
    timestamp_utc: dt.datetime
    value: float
    unit: str
    averaging_period: str


@dataclass(frozen=True)
class ComparabilityEvidence:
    measurement_semantics_confirmed: bool
    units_compatible: bool
    averaging_periods_compatible: bool
    timestamp_semantics_confirmed: bool
    locations_comparable: bool

    @property
    def validated(self) -> bool:
        return all((self.measurement_semantics_confirmed, self.units_compatible,
                    self.averaging_periods_compatible, self.timestamp_semantics_confirmed,
                    self.locations_comparable))


@dataclass(frozen=True)
class ComparisonResult:
    status: str
    pair_count: int
    mean_signed_difference: float | None
    mae: float | None
    rmse: float | None
    temporal_correlation: float | None
    day_pair_count: int
    day_mean_signed_difference: float | None
    night_pair_count: int
    night_mean_signed_difference: float | None
    note: str


def _pearson(left: list[float], right: list[float]) -> float | None:
    if len(left) < 3 or len(set(left)) < 2 or len(set(right)) < 2:
        return None
    mx, my = statistics.fmean(left), statistics.fmean(right)
    numerator = sum((x - mx) * (y - my) for x, y in zip(left, right))
    denom = math.sqrt(sum((x - mx) ** 2 for x in left) * sum((y - my) ** 2 for y in right))
    return numerator / denom if denom else None


def circular_difference_degrees(left: float, right: float) -> float:
    """Signed shortest left-minus-right direction difference in [-180, 180)."""
    return (left - right + 180.0) % 360.0 - 180.0


def _circular_correlation(left: list[float], right: list[float]) -> float | None:
    if len(left) < 3:
        return None
    x, y = [math.radians(v) for v in left], [math.radians(v) for v in right]
    mx = math.atan2(sum(math.sin(v) for v in x), sum(math.cos(v) for v in x))
    my = math.atan2(sum(math.sin(v) for v in y), sum(math.cos(v) for v in y))
    sx, sy = [math.sin(v - mx) for v in x], [math.sin(v - my) for v in y]
    denom = math.sqrt(sum(v * v for v in sx) * sum(v * v for v in sy))
    return sum(a * b for a, b in zip(sx, sy)) / denom if denom else None


def compare_series(municipal: list[SeriesPoint], reference: list[SeriesPoint],
                   evidence: ComparabilityEvidence, *, tolerance_seconds: int = 300,
                   minimum_pairs: int = 3, minimum_period_pairs: int = 10) -> ComparisonResult:
    """One-to-one nearest-time join; no interpolation, no silent unit conversion.

    The result never emits validated error metrics until the caller has
    supplied all five explicit comparability attestations and the minimum
    number of pairs is available. Differences are municipal minus reference.
    """
    if tolerance_seconds < 0 or minimum_pairs < 1 or minimum_period_pairs < 1:
        raise ValueError("non-negative alignment tolerance and positive pair-count requirements required")
    if any(point.timestamp_utc.tzinfo is None for point in municipal + reference):
        return ComparisonResult("NOT_COMPARABLE: naive timestamp", 0, None, None, None, None,
                                0, None, 0, None, "Timestamp must be timezone-aware UTC.")
    if not municipal or not reference:
        return ComparisonResult("NOT_ASSESSED: empty series", 0, None, None, None, None,
                                0, None, 0, None, "At least one point from each source is required.")
    if len({p.field for p in municipal + reference}) != 1:
        return ComparisonResult("NOT_COMPARABLE: field mismatch", 0, None, None, None, None,
                                0, None, 0, None, "Compare one explicitly mapped field at a time.")
    if len({p.unit for p in municipal + reference}) != 1:
        return ComparisonResult("NOT_COMPARABLE: unit mismatch", 0, None, None, None, None,
                                0, None, 0, None, "No unit conversion is applied by this module.")
    if len({p.averaging_period for p in municipal + reference}) != 1:
        return ComparisonResult("NOT_COMPARABLE: averaging-period mismatch", 0, None, None, None, None,
                                0, None, 0, None, "Source periods must be documented as comparable.")
    refs = sorted(reference, key=lambda p: p.timestamp_utc.astimezone(UTC))
    used: set[int] = set()
    pairs: list[tuple[SeriesPoint, SeriesPoint]] = []
    for m in sorted(municipal, key=lambda p: p.timestamp_utc.astimezone(UTC)):
        candidates = [(abs((r.timestamp_utc.astimezone(UTC) - m.timestamp_utc.astimezone(UTC)).total_seconds()), i, r)
                      for i, r in enumerate(refs) if i not in used]
        if candidates:
            delta, index, r = min(candidates, key=lambda item: (item[0], item[1]))
            if delta <= tolerance_seconds:
                used.add(index)
                pairs.append((m, r))
    if len(pairs) < minimum_pairs:
        return ComparisonResult("NOT_ASSESSED: insufficient aligned pairs", len(pairs), None, None, None,
                                None, 0, None, 0, None,
                                f"Need {minimum_pairs} pairs within {tolerance_seconds}s; no validated metrics emitted.")
    if not evidence.validated:
        return ComparisonResult("NOT_VALIDATED: comparability evidence incomplete", len(pairs), None,
                                None, None, None, 0, None, 0, None,
                                "Aligned descriptive pairs exist, but at least one contract/location/time gate is false.")
    direction = pairs[0][0].field == "wind_direction"
    differences = [circular_difference_degrees(m.value, r.value) if direction else m.value - r.value
                   for m, r in pairs]
    absolute = [abs(value) for value in differences]
    day = [d for (m, _), d in zip(pairs, differences) if 6 <= m.timestamp_utc.astimezone(LOCAL).hour < 18]
    night = [d for (m, _), d in zip(pairs, differences) if not 6 <= m.timestamp_utc.astimezone(LOCAL).hour < 18]
    corr = _circular_correlation([m.value for m, _ in pairs], [r.value for _, r in pairs]) if direction else _pearson([m.value for m, _ in pairs], [r.value for _, r in pairs])
    return ComparisonResult("VALIDATED_METRICS", len(pairs), statistics.fmean(differences),
                            statistics.fmean(absolute), math.sqrt(statistics.fmean(d * d for d in differences)),
                            corr, len(day), statistics.fmean(day) if len(day) >= minimum_period_pairs else None,
                            len(night), statistics.fmean(night) if len(night) >= minimum_period_pairs else None,
                            f"Municipal minus reference; day/night means require {minimum_period_pairs} pairs per segment.")


def knots_to_metres_per_second(value: float) -> float:
    """Explicit exact conversion: 1 international knot = 0.514444 m/s."""
    return value * 0.514444
