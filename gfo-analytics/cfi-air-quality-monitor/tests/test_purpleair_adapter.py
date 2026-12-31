from __future__ import annotations

import datetime as dt
import hashlib
import io
import json
import tempfile
import unittest
import urllib.error
import urllib.parse
from email.message import Message
from pathlib import Path
from unittest.mock import Mock

from src.cfi_aqm_sources import AcquisitionPlan, BudgetLedger, PurpleAirAdapter, SourceError
from src.cfi_aqm_sources.purpleair import BudgetExceeded, provenance_record, write_raw_blob


ROOT = Path(__file__).parents[1]
FIXTURE = ROOT / "fixtures" / "purpleair" / "sensors-data.synthetic.json"


def plan(*, calls=10, points=1000, points_per_call=100, interval=300, modified_since=None):
    return AcquisitionPlan(
        source_id="purpleair",
        interval_seconds=interval,
        max_calls_per_day=calls,
        max_points_per_day=points,
        points_per_call_ceiling=points_per_call,
        sensor_ids=("7654321", "7654322"),
        fields=(
            "sensor_index", "name", "latitude", "longitude", "location_type", "last_seen",
            "pm2.5_atm_a", "pm2.5_atm_b", "pm2.5_cf_1_a", "pm2.5_cf_1_b",
            "temperature", "humidity", "pressure", "channel_flags", "confidence",
        ),
        modified_since=modified_since,
    )


class Response:
    status = 200
    headers = {"Content-Type": "application/json"}

    def __init__(self, body):
        self.body = body

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def read(self):
        return self.body


class PurpleAirAdapterTests(unittest.TestCase):
    def test_live_access_is_disabled_until_explicitly_authorized(self):
        with tempfile.TemporaryDirectory() as tmp:
            configured = plan()
            ledger = BudgetLedger(Path(tmp) / "budget.sqlite3", configured)
            opener = Mock(side_effect=AssertionError("network must not be called"))
            adapter = PurpleAirAdapter("synthetic-key", ledger, opener=opener)
            with self.assertRaisesRegex(SourceError, "disabled"):
                adapter.fetch(configured)
            opener.assert_not_called()
            self.assertFalse(ledger.path.exists())

    def test_synthetic_fixture_preserves_sensor_identity_channels_and_values(self):
        raw = FIXTURE.read_bytes()
        response = __import__("src.cfi_aqm_sources.adapter", fromlist=["SourceResponse"]).SourceResponse(
            source_id="purpleair",
            request_url="https://api.purpleair.com/v1/sensors?show_only=7654321%2C7654322",
            requested_at_utc="2026-12-31T00:00:00+00:00",
            completed_at_utc="2026-12-31T00:00:01+00:00",
            http_status=200,
            content_type="application/json",
            raw_body=raw,
        )
        adapter = PurpleAirAdapter(None, BudgetLedger(Path("/unused"), plan()))
        records = adapter.parse(response)
        observations = adapter.observations(response)
        self.assertEqual([r.sensor_id for r in records], ["7654321", "7654322"])
        self.assertEqual([r.indoor_outdoor for r in records], ["outdoor", "indoor"])
        self.assertEqual(records[0].source_time_utc, "2026-12-31T09:40:00+00:00")
        pair = {(o.field, o.channel): o for o in observations if o.sensor_id == "7654321"}
        self.assertEqual(pair[("pm2.5_atm_a", "A")].numeric_value, 18.2)
        self.assertEqual(pair[("pm2.5_atm_b", "B")].numeric_value, 17.8)
        self.assertEqual(pair[("pm2.5_cf_1_a", "A")].numeric_value, 16.7)
        self.assertEqual(pair[("pm2.5_atm_a", "A")].unit, "µg/m³")
        self.assertEqual(pair[("temperature", None)].unit, "°F")
        self.assertIsNone(pair[("pressure", None)].unit)
        self.assertIn("unit_unconfirmed", pair[("pressure", None)].quality_flags)
        self.assertIn("purpleair_atm_output_unmodified", pair[("pm2.5_atm_a", "A")].quality_flags)
        self.assertIn("purpleair_cf1_output_unmodified", pair[("pm2.5_cf_1_a", "A")].quality_flags)

    def test_request_auth_is_header_only_raw_body_is_exact_and_budget_is_persistent(self):
        with tempfile.TemporaryDirectory() as tmp:
            configured = plan(calls=1, modified_since=1798709000)
            ledger = BudgetLedger(Path(tmp) / "budget.sqlite3", configured)
            raw = FIXTURE.read_bytes()
            seen = []

            def opener(request, timeout):
                seen.append((request, timeout))
                return Response(raw)

            now = dt.datetime(2026, 12, 31, 1, 0, tzinfo=dt.timezone.utc)
            adapter = PurpleAirAdapter("synthetic-secret", ledger, live_authorized=True, opener=opener, clock=lambda: now)
            response = adapter.fetch(configured)
            self.assertEqual(response.raw_body, raw)
            self.assertEqual(hashlib.sha256(response.raw_body).hexdigest(), hashlib.sha256(raw).hexdigest())
            request, timeout = seen[0]
            self.assertEqual(request.get_header("X-api-key"), "synthetic-secret")
            self.assertNotIn("synthetic-secret", request.full_url)
            query = urllib.parse.parse_qs(urllib.parse.urlsplit(request.full_url).query)
            self.assertEqual(query["show_only"], ["7654321,7654322"])
            self.assertEqual(query["modified_since"], ["1798709000"])
            self.assertEqual(timeout, 20)
            path, digest = write_raw_blob(Path(tmp) / "raw", raw)
            self.assertEqual(path.read_bytes(), raw)
            self.assertEqual(path.stem, digest)
            metadata = provenance_record(configured, response, raw_path=str(path.relative_to(Path(tmp))))
            self.assertEqual(metadata["sha256"], hashlib.sha256(raw).hexdigest())
            self.assertEqual(metadata["raw_path"], f"raw/{digest[:2]}/{digest}.json")
            self.assertNotIn("synthetic-secret", json.dumps(metadata))
            second = PurpleAirAdapter("synthetic-secret", ledger, live_authorized=True, opener=opener, clock=lambda: now + dt.timedelta(seconds=301))
            with self.assertRaisesRegex(BudgetExceeded, "daily_request_limit"):
                second.fetch(configured)
            self.assertEqual(len(seen), 1)

    def test_rate_limit_preserves_error_body_and_sets_independent_backoff(self):
        with tempfile.TemporaryDirectory() as tmp:
            configured = plan()
            ledger = BudgetLedger(Path(tmp) / "budget.sqlite3", configured)
            body = b'{"error":"rate limited"}'
            headers = Message()
            headers["Content-Type"] = "application/json"
            headers["Retry-After"] = "600"
            calls = []

            def opener(request, timeout):
                calls.append(request.full_url)
                raise urllib.error.HTTPError(request.full_url, 429, "Too Many Requests", headers, io.BytesIO(body))

            now = dt.datetime(2026, 12, 31, 2, 0, tzinfo=dt.timezone.utc)
            adapter = PurpleAirAdapter("synthetic-secret", ledger, live_authorized=True, opener=opener, clock=lambda: now)
            response = adapter.fetch(configured)
            self.assertEqual(response.error_kind, "rate_limited")
            self.assertEqual(response.raw_body, body)
            self.assertEqual(response.retry_after_seconds, 600)
            with self.assertRaises(BudgetExceeded) as raised:
                adapter.fetch(configured)
            self.assertEqual(raised.exception.retry_after_seconds, 600)
            self.assertEqual(len(calls), 1)

    def test_transport_failure_uses_source_local_exponential_backoff(self):
        with tempfile.TemporaryDirectory() as tmp:
            configured = plan()
            ledger = BudgetLedger(Path(tmp) / "budget.sqlite3", configured)
            calls = []

            def opener(_request, timeout):
                calls.append(timeout)
                raise urllib.error.URLError("synthetic connection reset")

            now = dt.datetime(2026, 12, 31, 3, 0, tzinfo=dt.timezone.utc)
            adapter = PurpleAirAdapter("synthetic-secret", ledger, live_authorized=True, opener=opener, clock=lambda: now)
            response = adapter.fetch(configured)
            self.assertEqual(response.error_kind, "temporary_transport_failure")
            self.assertEqual(response.retry_after_seconds, 30)
            with self.assertRaises(BudgetExceeded) as raised:
                adapter.fetch(configured)
            self.assertEqual(raised.exception.retry_after_seconds, 30)
            self.assertEqual(len(calls), 1)


if __name__ == "__main__":
    unittest.main()
