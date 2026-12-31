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

from src.cfi_aqm_sources import AcquisitionPlan, RHMZRSAdapter, RHMZRSRequestGate, SourceError, SourceResponse
from src.cfi_aqm_sources.rhmzrs import DEFAULT_ACQUISITION_PLAN, FEED_URL, SOURCE_ID, provenance_record, write_raw_blob

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "fixtures/rhmzrs/meteo.synthetic.json"


class FakeResponse:
    status = 200

    def __init__(self, body: bytes, headers=None):
        self.body = body
        self.headers = headers or {"Content-Type": "application/json"}

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def read(self):
        return self.body


def make_plan(**overrides):
    values = {
        "source_id": SOURCE_ID,
        "interval_seconds": 900,
        "max_calls_per_day": 96,
        "max_points_per_day": 96,
        "points_per_call_ceiling": 1,
        "sensor_ids": ("0000051115",),
        "fields": tuple(DEFAULT_ACQUISITION_PLAN.fields),
    }
    values.update(overrides)
    return AcquisitionPlan(**values)


def source_response(body: bytes, *, acquisition_id="synthetic-acq"):
    return SourceResponse(SOURCE_ID, FEED_URL, "2026-12-31T12:16:00+00:00", "2026-12-31T12:16:01+00:00",
                          200, "application/json", body, acquisition_id=acquisition_id)


class RHMZRSAdapterTests(unittest.TestCase):
    def test_live_access_is_disabled_by_default_without_network_or_gate_creation(self):
        with tempfile.TemporaryDirectory() as tmp:
            gate = RHMZRSRequestGate(Path(tmp) / "gate.sqlite3")
            opener = Mock(side_effect=AssertionError("network must not be called"))
            adapter = RHMZRSAdapter(gate, opener=opener)
            with self.assertRaisesRegex(SourceError, "disabled"):
                adapter.fetch(DEFAULT_ACQUISITION_PLAN)
            opener.assert_not_called()
            self.assertFalse(gate.path.exists())

    def test_synthetic_feed_preserves_timestamp_contract_and_correction_revisions(self):
        raw = FIXTURE.read_bytes()
        adapter = RHMZRSAdapter(RHMZRSRequestGate(Path("/unused/gate.sqlite3")))
        records = adapter.parse(source_response(raw))
        # One exact repeated row collapses; a corrected row at the same source
        # timestamp remains a distinct revision; the next timestamp remains.
        self.assertEqual(len(records), 3)
        self.assertEqual(records[0].station_id, "0000051115")
        self.assertEqual(records[0].source_time_raw, "2026-12-31T12:00:00")
        self.assertEqual(records[0].source_time_naive, "2026-12-31T12:00:00")
        self.assertIsNone(records[0].source_time_utc)
        self.assertIn("source_timestamp_timezone_unresolved", records[0].quality_flags)
        self.assertEqual(records[0].latitude, 44.79375)
        self.assertEqual(records[0].longitude, 17.20577)
        self.assertNotEqual(records[0].revision_sha256, records[1].revision_sha256)
        self.assertEqual(records[0].revision_key[:2], records[1].revision_key[:2])
        self.assertEqual(records[0].measurements[0].numeric_value, 4.1)
        self.assertEqual(records[0].measurements[0].unit, "°C")
        self.assertEqual(records[0].measurements[2].unit, "hPa")
        self.assertEqual(records[0].measurements[2].semantic_status, "station_vs_sea_level_reference")
        self.assertIsNone(records[0].measurements[4].numeric_value)
        self.assertEqual(records[0].measurements[4].raw_value, "NW")
        later = records[2]
        by_field = {item.field: item for item in later.measurements}
        self.assertEqual(by_field["temperature_air"].missing_status, "NOT_MEASURED")
        self.assertEqual(by_field["relative_humidity"].missing_status, "NO_DATA")
        self.assertEqual(by_field["pressure"].missing_status, "MISSING_OR_NULL")
        self.assertEqual(by_field["wind_speed"].numeric_value, 0.0)
        self.assertEqual(by_field["wind_gust_max"].missing_status, "NO_DATA")

    def test_exact_response_sha_and_acquisition_provenance_are_preserved(self):
        raw = FIXTURE.read_bytes()
        response = source_response(raw, acquisition_id="test-acquisition-01")
        with tempfile.TemporaryDirectory() as tmp:
            path, digest = write_raw_blob(Path(tmp) / "raw", response.raw_body)
            self.assertEqual(path.read_bytes(), raw)
            self.assertEqual(digest, hashlib.sha256(raw).hexdigest())
            repeated, repeated_digest = write_raw_blob(Path(tmp) / "raw", raw)
            self.assertEqual((repeated, repeated_digest), (path, digest))
            meta = provenance_record(response, path.relative_to(Path(tmp)).as_posix())
            self.assertEqual(meta["acquisition_id"], "test-acquisition-01")
            self.assertEqual(meta["response_sha256"], digest)
            self.assertEqual(meta["byte_count"], len(raw))
            self.assertEqual(meta["requested_at_utc"], response.requested_at_utc)

    def test_fetch_uses_public_feed_and_keeps_success_bytes_exact(self):
        with tempfile.TemporaryDirectory() as tmp:
            now = dt.datetime(2026, 12, 31, 12, 0, tzinfo=dt.timezone.utc)
            raw = FIXTURE.read_bytes()
            calls = []

            def opener(request, timeout):
                calls.append((request.full_url, request.get_header("Accept"), timeout))
                return FakeResponse(raw)

            gate = RHMZRSRequestGate(Path(tmp) / "gate.sqlite3")
            adapter = RHMZRSAdapter(gate, live_authorized=True, opener=opener, clock=lambda: now)
            response = adapter.fetch(DEFAULT_ACQUISITION_PLAN)
            self.assertTrue(response.request_url.startswith(FEED_URL + "?t="))
            self.assertEqual(response.raw_body, raw)
            self.assertEqual(response.http_status, 200)
            self.assertEqual(len(calls), 1)
            self.assertEqual(calls[0][0], response.request_url)
            self.assertEqual(calls[0][1:], ("application/json", 20))
            self.assertTrue(response.acquisition_id)

    def test_retry_after_is_persistent_and_transport_uses_backoff(self):
        with tempfile.TemporaryDirectory() as tmp:
            gate_path = Path(tmp) / "gate.sqlite3"
            now = dt.datetime(2026, 12, 31, 12, 0, tzinfo=dt.timezone.utc)
            headers = Message()
            headers["Content-Type"] = "application/json"
            headers["Retry-After"] = "1200"
            body = b'{"error":"busy"}'

            def fail(_request, timeout):
                raise urllib.error.HTTPError(FEED_URL, 429, "Too Many Requests", headers, io.BytesIO(body))

            first_gate = RHMZRSRequestGate(gate_path)
            first = RHMZRSAdapter(first_gate, live_authorized=True, opener=fail, clock=lambda: now)
            response = first.fetch(DEFAULT_ACQUISITION_PLAN)
            self.assertEqual(response.raw_body, body)
            self.assertEqual(response.error_kind, "rate_limited")
            self.assertEqual(response.retry_after_seconds, 1200)

            next_now = now + dt.timedelta(seconds=901)
            second_gate = RHMZRSRequestGate(gate_path)
            second_opener = Mock(side_effect=AssertionError("persistent backoff should block request"))
            second = RHMZRSAdapter(second_gate, live_authorized=True, opener=second_opener, clock=lambda: next_now)
            with self.assertRaisesRegex(SourceError, "backoff"):
                second.fetch(DEFAULT_ACQUISITION_PLAN)
            second_opener.assert_not_called()

    def test_request_interval_and_utc_day_limit_survive_adapter_recreation(self):
        with tempfile.TemporaryDirectory() as tmp:
            gate_path = Path(tmp) / "gate.sqlite3"
            plan = make_plan(interval_seconds=1, max_calls_per_day=1, max_points_per_day=1)
            now = dt.datetime(2026, 12, 31, 12, 0, tzinfo=dt.timezone.utc)
            first = RHMZRSAdapter(RHMZRSRequestGate(gate_path, interval_seconds=1, max_calls_per_day=1),
                                  live_authorized=True, opener=lambda *_args, **_kwargs: FakeResponse(b"[]"),
                                  clock=lambda: now)
            self.assertEqual(first.fetch(plan).http_status, 200)
            next_opener = Mock(side_effect=AssertionError("daily cap should block request"))
            next_adapter = RHMZRSAdapter(RHMZRSRequestGate(gate_path, interval_seconds=1, max_calls_per_day=1),
                live_authorized=True, opener=next_opener, clock=lambda: now + dt.timedelta(seconds=2))
            with self.assertRaisesRegex(SourceError, "UTC-day request limit"):
                next_adapter.fetch(plan)
            next_opener.assert_not_called()

    def test_plan_cannot_exceed_or_disagree_with_persistent_gate_limits(self):
        with tempfile.TemporaryDirectory() as tmp:
            gate = RHMZRSRequestGate(Path(tmp) / "gate.sqlite3", interval_seconds=300, max_calls_per_day=10)
            adapter = RHMZRSAdapter(gate, live_authorized=True, opener=Mock())
            with self.assertRaisesRegex(SourceError, "limits do not match"):
                adapter.fetch(DEFAULT_ACQUISITION_PLAN)

    def test_source_rejects_non_array_or_wrong_source_payload(self):
        adapter = RHMZRSAdapter(RHMZRSRequestGate(Path("/unused/gate.sqlite3")))
        bad = SourceResponse(SOURCE_ID, FEED_URL, "t0", "t1", 200, "application/json", b'{"data":[]}')
        with self.assertRaisesRegex(SourceError, "root must be an array"):
            adapter.parse(bad)
        wrong = SourceResponse("other", FEED_URL, "t0", "t1", 200, "application/json", b"[]")
        with self.assertRaisesRegex(SourceError, "another source"):
            adapter.parse(wrong)


if __name__ == "__main__":
    unittest.main()
