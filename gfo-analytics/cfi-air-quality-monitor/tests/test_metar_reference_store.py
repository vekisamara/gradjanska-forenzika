from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from src.cfi_aqm_sources.adapter import AcquisitionPlan, SourceError, SourceResponse
from src.cfi_aqm_sources.metar import DEFAULT_FIELDS, SOURCE_ID, MetarAdapter, MetarRequestGate
from src.cfi_aqm_sources.reference_store import ReferenceStore

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "fixtures" / "metar" / "lqbk.synthetic.json"
NOW = dt.datetime(2026, 12, 31, 3, 0, tzinfo=dt.timezone.utc)


def make_plan():
    return AcquisitionPlan(SOURCE_ID, 900, 96, 400, 400, ("LQBK",), DEFAULT_FIELDS)


def make_response(body: bytes, acquisition_id: str):
    return SourceResponse(SOURCE_ID, "https://example.invalid/metar?ids=LQBK", NOW.isoformat(),
                          NOW.isoformat(), 200, "application/json", body, acquisition_id=acquisition_id)


class MetarReferenceStoreTests(unittest.TestCase):
    def observations(self, body):
        response = make_response(body, "parse-only")
        return MetarAdapter(MetarRequestGate(Path(tempfile.gettempdir()) / "not-used-met-002.sqlite3")).parse(response)

    def test_duplicate_observations_deduplicate_across_acquisitions_and_corrections_remain(self):
        body = FIXTURE.read_bytes()
        records = self.observations(body)
        corrected_payload = json.loads(body)
        corrected_payload[0]["rawOb"] = "METAR COR LQBK 310230Z 18006KT CAVOK 10/04 Q1013"
        corrected = json.dumps(corrected_payload).encode()
        corrected_record = self.observations(corrected)[0]
        with tempfile.TemporaryDirectory() as tmp:
            store = ReferenceStore(Path(tmp) / "reference")
            store.record(make_response(body, "aq-1"), make_plan(), records)
            store.record(make_response(body, "aq-2"), make_plan(), records)
            store.record(make_response(corrected, "aq-3"), make_plan(), (corrected_record,))
            con = sqlite3.connect(store.database)
            self.assertEqual(con.execute("SELECT count(*) FROM acquisition").fetchone()[0], 3)
            # Exact repeated observation report has one record; corrected METAR at the same epoch remains.
            self.assertEqual(con.execute("SELECT count(*) FROM metar_report WHERE observation_epoch=?", (records[0].source_time_raw,)).fetchone()[0], 2)
            self.assertEqual(con.execute("SELECT count(*) FROM metar_report_acquisition").fetchone()[0], 5)
            con.close()
            self.assertEqual(store.verify()["status"], "PASS")

    def test_interrupted_database_publication_keeps_raw_and_replay_recovers(self):
        body = FIXTURE.read_bytes()
        records = self.observations(body)
        with tempfile.TemporaryDirectory() as tmp:
            store = ReferenceStore(Path(tmp) / "reference")
            con = sqlite3.connect(store.database)
            con.execute("CREATE TRIGGER reject_acquisition BEFORE INSERT ON acquisition BEGIN SELECT RAISE(ABORT,'injected interruption'); END")
            con.commit()
            con.close()
            response = make_response(body, "aq-interrupted")
            with self.assertRaisesRegex(sqlite3.IntegrityError, "injected interruption"):
                store.record(response, make_plan(), records)
            self.assertEqual(store.verify()["status"], "FAIL")
            self.assertIn("pending_recovery_records", store.verify()["detail"])
            self.assertEqual(hashlib.sha256(next(store.raw_root.rglob("*.json")).read_bytes()).hexdigest(),
                             hashlib.sha256(body).hexdigest())
            con = sqlite3.connect(store.database)
            con.execute("DROP TRIGGER reject_acquisition")
            con.commit()
            con.close()
            # Startup recovery completes DB publication from fsynced exact response bytes.
            adapter = MetarAdapter(MetarRequestGate(Path(tmp) / "recovery-gate.sqlite3"))
            self.assertEqual(store.recover_pending(adapter, make_plan()), 1)
            self.assertEqual(store.verify()["status"], "PASS")

    def test_verifier_detects_raw_hash_tampering(self):
        body = FIXTURE.read_bytes()
        with tempfile.TemporaryDirectory() as tmp:
            store = ReferenceStore(Path(tmp) / "reference")
            store.record(make_response(body, "aq-tamper"), make_plan(), self.observations(body))
            blob = next(store.raw_root.rglob("*.json"))
            blob.write_bytes(b"changed")
            report = store.verify()
            self.assertEqual(report["status"], "FAIL")
            self.assertIn("raw_hash_mismatch", report["detail"])

    def test_readonly_verification_does_not_change_database_or_filesystem_hashes(self):
        body = FIXTURE.read_bytes()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "reference"
            store = ReferenceStore(root)
            store.record(make_response(body, "aq-readonly"), make_plan(), self.observations(body))
            def tree_hashes():
                return {str(path.relative_to(root)): hashlib.sha256(path.read_bytes()).hexdigest()
                        for path in sorted(root.rglob("*")) if path.is_file()}
            before = tree_hashes()
            result = ReferenceStore.verify_readonly(root)
            after = tree_hashes()
            self.assertEqual(result["status"], "PASS")
            self.assertEqual(before, after)

    def test_readonly_verification_missing_storage_is_not_assessed_and_creates_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            missing = Path(tmp) / "does-not-exist"
            result = ReferenceStore.verify_readonly(missing)
            self.assertEqual(result["status"], "NOT_ASSESSED")
            self.assertFalse(missing.exists())

    def test_exact_relocated_deployment_layout_imports_without_pythonpath(self):
        body = FIXTURE.read_bytes()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            install = root / "cfi-aqm-metar-reference"
            install.mkdir()
            shutil.copy2(ROOT / "deploy" / "run_metar_reference.py", install / "run_metar_reference.py")
            shutil.copytree(ROOT / "src", install / "src")
            store_root = root / "reference-store"
            store = ReferenceStore(store_root)
            store.record(make_response(body, "aq-layout"), make_plan(), self.observations(body))
            config = root / "config.json"
            config.write_text(json.dumps({"live_enabled": False, "station_id": "LQBK",
                                          "interval_seconds": 900, "max_calls_per_utc_day": 96,
                                          "history_hours": 2, "root": str(store_root)}))
            env = os.environ.copy()
            env.pop("PYTHONPATH", None)
            command = [sys.executable, str(install / "run_metar_reference.py"), "--config", str(config), "--verify"]
            result = subprocess.run(command, cwd=root, env=env, capture_output=True, text=True, check=False)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn('"status": "PASS"', result.stdout)

    def test_store_rejects_other_source_or_missing_acquisition_id(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = ReferenceStore(Path(tmp) / "reference")
            bad = SourceResponse("rhmzrs", "url", NOW.isoformat(), NOW.isoformat(), 200,
                                 "application/json", b"{}", acquisition_id="wrong-source")
            with self.assertRaisesRegex(SourceError, "matching independent"):
                store.record(bad, make_plan())
            response = SourceResponse(SOURCE_ID, "url", NOW.isoformat(), NOW.isoformat(), 200,
                                      "application/json", b"{}")
            with self.assertRaisesRegex(SourceError, "acquisition_id"):
                store.record(response, make_plan())

    def test_runner_configuration_defaults_to_disabled_and_rejects_other_station(self):
        config_template = ROOT / "deploy" / "metar_trial_config.example.json"
        config = json.loads(config_template.read_text())
        self.assertFalse(config["live_enabled"])
        with tempfile.TemporaryDirectory() as tmp:
            config["root"] = str(Path(tmp) / "reference")
            config_path = Path(tmp) / "config.json"
            config_path.write_text(json.dumps(config))
            runner = ROOT / "deploy" / "run_metar_reference.py"
            disabled = subprocess.run([sys.executable, str(runner), "--config", str(config_path)],
                                      capture_output=True, text=True, check=False)
            self.assertEqual(disabled.returncode, 2)
            self.assertIn("live acquisition is disabled", disabled.stderr)
            config["history_hours"] = 1.5
            config_path.write_text(json.dumps(config))
            fractional = subprocess.run([sys.executable, str(runner), "--config", str(config_path), "--verify"],
                                        capture_output=True, text=True, check=False)
            self.assertEqual(fractional.returncode, 2)
            self.assertIn("history_hours must be whole hours", fractional.stderr)
            config["station_id"] = "EDDF"
            config_path.write_text(json.dumps(config))
            wrong_station = subprocess.run([sys.executable, str(runner), "--config", str(config_path)],
                                           capture_output=True, text=True, check=False)
            self.assertEqual(wrong_station.returncode, 2)
            self.assertIn("restricted to station LQBK", wrong_station.stderr)


if __name__ == "__main__":
    unittest.main()
