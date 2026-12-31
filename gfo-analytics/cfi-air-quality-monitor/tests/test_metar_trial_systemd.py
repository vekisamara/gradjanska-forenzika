from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
import unittest
from pathlib import Path
from unittest.mock import patch

from src.cfi_aqm_sources.adapter import AcquisitionPlan, SourceError, SourceResponse
from src.cfi_aqm_sources.metar import DEFAULT_FIELDS, SOURCE_ID, MetarAdapter, MetarRequestGate
from src.cfi_aqm_sources.reference_store import ReferenceStore

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "deploy"))
import metar_trial_control
import metar_trial_summary

UTC = dt.timezone.utc
NOW = dt.datetime(2026, 12, 31, 17, 0, tzinfo=UTC)


def plan():
    return AcquisitionPlan(SOURCE_ID, 900, 96, 400, 400, ("LQBK",), DEFAULT_FIELDS)


def response():
    body = json.dumps([{"icaoId": "LQBK", "obsTime": 1798736400, "rawOb": "METAR LQBK 311700Z 18005KT CAVOK 10/04 Q1013",
                        "temp": 10, "dewp": 4, "wspd": 5, "wdir": 180, "wgst": None, "altim": 1013}]).encode()
    return SourceResponse(SOURCE_ID, "https://example.invalid/metar?ids=LQBK&hours=2", NOW.isoformat(),
                          NOW.isoformat(), 200, "application/json", body, acquisition_id="trial-aq-1")


def file_hashes(root: Path):
    return {str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(root.rglob("*")) if p.is_file()}


class MetarTrialSystemdTests(unittest.TestCase):
    def test_system_units_are_session_independent_serialized_and_hardened(self):
        service = (ROOT / "deploy/cfi-aqm-metar-collect.service").read_text()
        timer = (ROOT / "deploy/cfi-aqm-metar-collect.timer").read_text()
        expiry = (ROOT / "deploy/cfi-aqm-metar-trial-expire.service").read_text()
        self.assertIn("User=cfi-meteo", service)
        self.assertIn("Type=oneshot", service)
        self.assertIn("--bounded-trial", service)
        self.assertIn("ReadWritePaths=/var/lib/cfi-aqm-meteo", service)
        self.assertNotIn("ReadWritePaths=/etc", service)
        self.assertIn("OnUnitActiveSec=15min", timer)
        self.assertIn("Persistent=true", timer)
        self.assertIn("OnCalendar=__TRIAL_EXPIRES_AT_UTC__", (ROOT / "deploy/cfi-aqm-metar-trial-expire.timer.in").read_text())
        self.assertIn("ReadWritePaths=/etc/cfi-aqm-meteo", expiry)
        self.assertNotIn("/var/lib/cfi-aqm-meteo", expiry)

    def test_all_unit_files_validate_with_generated_absolute_deadline(self):
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp)
            names = ("cfi-aqm-metar-collect.service", "cfi-aqm-metar-collect.timer",
                     "cfi-aqm-metar-trial-expire.service")
            for name in names:
                (dest / name).write_bytes((ROOT / "deploy" / name).read_bytes())
            rendered = (ROOT / "deploy/cfi-aqm-metar-trial-expire.timer.in").read_text().replace(
                "__TRIAL_EXPIRES_AT_UTC__", "2027-01-01 17:08:56 UTC")
            (dest / "cfi-aqm-metar-trial-expire.timer").write_text(rendered)
            result = subprocess.run(["systemd-analyze", "verify", *[str(dest / n) for n in
                                    (*names, "cfi-aqm-metar-trial-expire.timer")]],
                                    capture_output=True, text=True, check=False)
            self.assertEqual(result.returncode, 0, result.stderr)

    def test_expired_bounded_runner_fails_before_creating_store_or_networking(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            config = root / "config.json"
            config.write_text(json.dumps({"live_enabled": True, "station_id": "LQBK", "interval_seconds": 900,
                                          "max_calls_per_utc_day": 96, "history_hours": 2,
                                          "root": str(root / "evidence"),
                                          "trial_expires_at_utc": "2026-12-31T16:59:59Z"}))
            result = subprocess.run([sys.executable, str(ROOT / "deploy/run_metar_reference.py"),
                                     "--config", str(config), "--bounded-trial"], capture_output=True, text=True)
            self.assertEqual(result.returncode, 2)
            self.assertIn("has expired", result.stderr)
            self.assertFalse((root / "evidence").exists())

    def test_request_gate_serializes_competing_acquisition_starts(self):
        with tempfile.TemporaryDirectory() as tmp:
            gate = MetarRequestGate(Path(tmp) / "gate.sqlite3")
            barrier = Barrier(2)
            def reserve():
                barrier.wait()
                try:
                    gate.reserve(NOW)
                    return "accepted"
                except SourceError:
                    return "rejected"
            with ThreadPoolExecutor(max_workers=2) as pool:
                results = list(pool.map(lambda _n: reserve(), range(2)))
            self.assertCountEqual(results, ["accepted", "rejected"])

    def test_readonly_trial_summary_reports_counts_coverage_and_gate_without_mutation(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "evidence"
            store = ReferenceStore(root)
            adapter = MetarAdapter(MetarRequestGate(Path(tmp) / "unused.sqlite3"))
            observed = adapter.parse(response())
            prior = response()
            prior = SourceResponse(prior.source_id, prior.request_url,
                                   (NOW - dt.timedelta(days=1)).isoformat(),
                                   (NOW - dt.timedelta(days=1)).isoformat(), prior.http_status,
                                   prior.content_type, prior.raw_body, acquisition_id="prior-aq")
            store.record(prior, plan(), observed)
            store.record(response(), plan(), observed)
            gate = MetarRequestGate(root / "request-gate.sqlite3")
            gate.reserve(NOW - dt.timedelta(days=1))
            gate.reserve(NOW)
            gate.reserve(NOW + dt.timedelta(minutes=15))
            config = Path(tmp) / "config.json"
            config.write_text(json.dumps({"trial_started_at_utc": NOW.isoformat(),
                                          "trial_expires_at_utc": (NOW + dt.timedelta(hours=24)).isoformat()}))
            before = file_hashes(root)
            report = metar_trial_summary.summarize(root, root / "request-gate.sqlite3", NOW.isoformat(),
                                                    (NOW + dt.timedelta(hours=24)).isoformat())
            after = file_hashes(root)
            self.assertEqual(report["status"], "PASS")
            self.assertEqual(report["acquisitions_total"], 1)
            self.assertEqual(report["successful_acquisitions"], 1)
            self.assertEqual(report["failed_acquisitions"], 0)
            self.assertEqual(report["unique_reports"], 1)
            self.assertEqual(report["request_gate_total"], 2)
            self.assertEqual(report["request_gate_max_per_utc_day"], 2)
            self.assertEqual(before, after)

    def test_expiry_control_disables_config_only_at_or_after_deadline(self):
        with tempfile.TemporaryDirectory() as tmp:
            config_path = Path(tmp) / "config.json"
            config_path.write_text(json.dumps({"live_enabled": True,
                                               "trial_expires_at_utc": "2026-12-31T16:59:59Z"}))
            with patch("metar_trial_control.os.geteuid", return_value=0), \
                 patch("metar_trial_control.os.fchown"), \
                 patch("metar_trial_control.subprocess.run") as run:
                metar_trial_control.disable_trial(config_path, require_expired=True)
            self.assertFalse(json.loads(config_path.read_text())["live_enabled"])
            self.assertEqual(run.call_count, 2)


if __name__ == "__main__":
    unittest.main()
