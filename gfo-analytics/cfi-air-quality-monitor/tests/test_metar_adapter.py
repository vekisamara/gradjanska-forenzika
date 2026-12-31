from __future__ import annotations

import datetime as dt
import hashlib
import io
import json
import tempfile
import unittest
import urllib.error
from email.message import Message
from pathlib import Path
from unittest.mock import Mock

from src.cfi_aqm_sources import AcquisitionPlan, SourceError, SourceResponse
from src.cfi_aqm_sources.metar import (
    DEFAULT_FIELDS,
    SOURCE_ID,
    MetarAdapter,
    MetarRequestGate,
    archive_response,
    relative_humidity_from_temperature_dewpoint,
)
from src.cfi_aqm_sources.meteo_compare import (
    ComparabilityEvidence,
    SeriesPoint,
    circular_difference_degrees,
    compare_series,
    knots_to_metres_per_second,
)

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "fixtures" / "metar" / "lqbk.synthetic.json"
NOW = dt.datetime(2026, 12, 31, 3, 0, tzinfo=dt.timezone.utc)


def plan():
    return AcquisitionPlan(SOURCE_ID, 900, 96, 96, 1, ("LQBK",), DEFAULT_FIELDS)


class FakeResponse:
    status = 200
    headers = {"Content-Type": "application/json"}

    def __init__(self, body):
        self.body = body

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def read(self, _size=-1):
        return self.body


class MetarAdapterTests(unittest.TestCase):
    def test_live_is_disabled_and_does_not_make_a_request(self):
        with tempfile.TemporaryDirectory() as tmp:
            gate = MetarRequestGate(Path(tmp) / "gate.sqlite3")
            opener = Mock(side_effect=AssertionError("network should stay unused"))
            adapter = MetarAdapter(gate, opener=opener, clock=lambda: NOW)
            with self.assertRaisesRegex(SourceError, "disabled"):
                adapter.fetch(plan())
            opener.assert_not_called()
            self.assertFalse(gate.path.exists())

    def test_synthetic_json_parse_units_rh_utc_and_exact_duplicate_dedup(self):
        body = FIXTURE.read_bytes()
        response = SourceResponse(SOURCE_ID, "https://example.invalid/metar", NOW.isoformat(), NOW.isoformat(),
                                  200, "application/json", body, acquisition_id="synthetic-aq")
        with tempfile.TemporaryDirectory() as tmp:
            adapter = MetarAdapter(MetarRequestGate(Path(tmp) / "unused.sqlite3"))
            records = adapter.parse(response)
        self.assertEqual(len(records), 2)
        first, second = records
        self.assertEqual(first.station_id, "LQBK")
        self.assertEqual(first.source_time_utc, "2026-12-31T02:30:00+00:00")
        self.assertEqual(first.temperature_c, 9)
        self.assertEqual(first.dewpoint_c, 3)
        self.assertEqual(first.wind_speed_knots, 5)
        self.assertIsNone(first.wind_gust_knots)
        self.assertEqual(first.wind_direction_deg_from_true_north, 170)
        self.assertEqual(first.altimeter_setting_unit, "hPa")
        self.assertAlmostEqual(first.relative_humidity_percent,
                               relative_humidity_from_temperature_dewpoint(9, 3))
        self.assertIn("relative_humidity_derived_magnus_17_625_243_04", first.quality_flags)
        self.assertEqual(second.wind_direction_raw, "VRB")
        self.assertIsNone(second.wind_direction_deg_from_true_north)
        self.assertIn("wind_direction_variable", second.quality_flags)
        self.assertEqual(first.dedup_key, records[0].dedup_key)

    def test_request_gate_and_429_backoff_are_source_local(self):
        with tempfile.TemporaryDirectory() as tmp:
            gate = MetarRequestGate(Path(tmp) / "gate.sqlite3", interval_seconds=900, max_calls_per_day=2)
            calls = []
            headers = Message()
            headers["Retry-After"] = "600"

            def rate_limited(_request, timeout):
                calls.append(timeout)
                raise urllib.error.HTTPError("https://example.invalid/metar", 429, "limited", headers, io.BytesIO(b'{"error":"limited"}'))

            clock_values = iter([NOW, NOW + dt.timedelta(seconds=1), NOW + dt.timedelta(seconds=2)])
            adapter = MetarAdapter(gate, live_authorized=True, opener=rate_limited, clock=lambda: next(clock_values))
            response = adapter.fetch(plan())
            self.assertEqual(response.error_kind, "rate_limited")
            self.assertEqual(response.raw_body, b'{"error":"limited"}')
            self.assertEqual(response.retry_after_seconds, 600)
            with self.assertRaisesRegex(SourceError, "backoff"):
                adapter.fetch(plan())
            self.assertEqual(len(calls), 1)

    def test_fake_success_archive_preserves_response_hash_and_request_limits(self):
        body = FIXTURE.read_bytes()
        with tempfile.TemporaryDirectory() as tmp:
            gate = MetarRequestGate(Path(tmp) / "gate.sqlite3", interval_seconds=900, max_calls_per_day=2)
            times = iter([NOW, NOW + dt.timedelta(seconds=2), NOW + dt.timedelta(seconds=3)])
            adapter = MetarAdapter(gate, live_authorized=True, opener=lambda *_a, **_k: FakeResponse(body),
                                   clock=lambda: next(times))
            response = adapter.fetch(plan())
            self.assertIn("ids=LQBK", response.request_url)
            self.assertIn("hours=2", response.request_url)
            provenance = archive_response(Path(tmp) / "raw", response, plan())
            raw_path = Path(tmp) / "raw" / provenance["raw_path"]
            self.assertEqual(raw_path.read_bytes(), body)
            self.assertEqual(provenance["sha256"], hashlib.sha256(body).hexdigest())
            self.assertEqual(provenance["http_status"], 200)
            with self.assertRaisesRegex(SourceError, "interval"):
                adapter.fetch(plan())

    def test_invalid_response_schema_is_rejected(self):
        response = SourceResponse(SOURCE_ID, "url", NOW.isoformat(), NOW.isoformat(), 200,
                                  "application/json", b'{"not":"an array"}')
        with tempfile.TemporaryDirectory() as tmp:
            adapter = MetarAdapter(MetarRequestGate(Path(tmp) / "gate.sqlite3"))
            with self.assertRaisesRegex(SourceError, "array"):
                adapter.parse(response)

    def test_hours_requires_documented_integer_range_without_rounding(self):
        with tempfile.TemporaryDirectory() as tmp:
            gate = MetarRequestGate(Path(tmp) / "gate.sqlite3")
            self.assertEqual(MetarAdapter(gate, hours=2).hours, 2)
            integral_float = MetarAdapter(gate, hours=2.0)
            self.assertEqual(integral_float.hours, 2)
            self.assertIn("hours=2", integral_float._url(plan()))
            for invalid in (2.5, 0, 721, True):
                with self.subTest(hours=invalid), self.assertRaisesRegex(ValueError, "integer from 1 through 720"):
                    MetarAdapter(gate, hours=invalid)


class MeteorologicalComparisonTests(unittest.TestCase):
    def setUp(self):
        self.evidence = ComparabilityEvidence(True, True, True, True, True)

    def points(self, values, *, source, field="temperature", unit="°C", start=NOW):
        return [SeriesPoint(source, source, field, start + dt.timedelta(minutes=15 * index), value,
                            unit, "instantaneous") for index, value in enumerate(values)]

    def test_metrics_only_emit_after_comparability_gate_and_multiple_pairs(self):
        municipal = self.points([11, 12, 13, 14], source="municipal")
        reference = self.points([10, 11, 12, 13], source="metar")
        blocked = compare_series(municipal, reference,
                                 ComparabilityEvidence(True, True, True, True, False),
                                 tolerance_seconds=0)
        self.assertEqual(blocked.status, "NOT_VALIDATED: comparability evidence incomplete")
        self.assertIsNone(blocked.mae)
        result = compare_series(municipal, reference, self.evidence, tolerance_seconds=0)
        self.assertEqual(result.status, "VALIDATED_METRICS")
        self.assertEqual(result.pair_count, 4)
        self.assertEqual(result.mean_signed_difference, 1)
        self.assertEqual(result.mae, 1)
        self.assertEqual(result.rmse, 1)
        self.assertAlmostEqual(result.temporal_correlation, 1)
        self.assertIsNone(result.night_mean_signed_difference)  # fewer than 10 pairs

    def test_unit_or_time_alignment_mismatch_is_not_compared(self):
        municipal = self.points([1, 2, 3], source="municipal")
        reference = self.points([1, 2, 3], source="metar", unit="knots")
        mismatch = compare_series(municipal, reference, self.evidence, tolerance_seconds=0)
        self.assertEqual(mismatch.status, "NOT_COMPARABLE: unit mismatch")
        far = self.points([1, 2, 3], source="metar", start=NOW + dt.timedelta(hours=1))
        not_aligned = compare_series(municipal, far, self.evidence, tolerance_seconds=60)
        self.assertEqual(not_aligned.pair_count, 0)
        self.assertIsNone(not_aligned.rmse)

    def test_wind_direction_uses_shortest_circular_difference_and_wind_conversion_is_explicit(self):
        self.assertEqual(circular_difference_degrees(350, 10), -20)
        self.assertEqual(circular_difference_degrees(10, 350), 20)
        self.assertAlmostEqual(knots_to_metres_per_second(10), 5.14444)
        municipal = self.points([350, 355, 5], source="municipal", field="wind_direction", unit="deg")
        reference = self.points([10, 15, 25], source="metar", field="wind_direction", unit="deg")
        result = compare_series(municipal, reference, self.evidence, tolerance_seconds=0)
        self.assertAlmostEqual(result.mean_signed_difference, -20)
        self.assertAlmostEqual(result.mae, 20)


if __name__ == "__main__":
    unittest.main()
