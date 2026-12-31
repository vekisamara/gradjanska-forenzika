from __future__ import annotations

import hashlib
import json
import os
import shutil
import sqlite3
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from src.cfi_aqm_sources.adapter import AcquisitionPlan, SourceResponse
from src.cfi_aqm_sources.metar import DEFAULT_FIELDS, SOURCE_ID, MetarAdapter, MetarRequestGate
from src.metar_analytics import KNOT_TO_MPS, publish_metar_analytics
from src.cfi_aqm_sources.reference_store import ReferenceStore

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "fixtures/metar/lqbk.synthetic.json"
PLAN = AcquisitionPlan(SOURCE_ID, 900, 96, 400, 400, ("LQBK",), DEFAULT_FIELDS)


class MetarAnalyticsTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.store = ReferenceStore(self.root / "evidence")
        self.adapter = MetarAdapter(MetarRequestGate(self.root / "gate.sqlite3"))
        self.body = FIXTURE.read_bytes()

    def tearDown(self):
        self.temp.cleanup()

    def response(self, acquisition_id, body=None):
        return SourceResponse(SOURCE_ID, "https://example.invalid/metar?ids=LQBK",
                              "2026-12-31T00:00:00Z", "2026-12-31T00:00:01Z", 200,
                              "application/json", body if body is not None else self.body,
                              acquisition_id=acquisition_id)

    def publish_fixture(self):
        first = self.response("aq-1")
        self.store.record(first, PLAN, self.adapter.parse(first))
        repeated = self.response("aq-2")
        self.store.record(repeated, PLAN, self.adapter.parse(repeated))
        changed = json.loads(self.body)
        changed[0]["rawOb"] = "METAR COR LQBK 310230Z 18006KT CAVOK 10/04 A2992"
        changed[0]["temp"] = 10
        changed[0]["dewp"] = 4
        corrected_body = json.dumps(changed, separators=(",", ":")).encode()
        corrected = self.response("aq-3", corrected_body)
        self.store.record(corrected, PLAN, self.adapter.parse(corrected))
        return corrected_body

    def test_json_altim_is_hpa_independent_of_raw_a_encoding(self):
        body = json.loads(self.body)
        body[0]["altim"] = 1013.2
        body[0]["rawOb"] = "METAR LQBK 310230Z 18006KT CAVOK 10/04 A2992"
        parsed = self.adapter.parse(self.response("parse", json.dumps(body).encode()))[0]
        self.assertEqual(parsed.altimeter_setting_raw, 1013.2)
        self.assertEqual(parsed.altimeter_setting_unit, "hPa")

    def test_snapshot_is_standalone_sanitized_and_preserves_report_identity(self):
        self.publish_fixture()
        # Simulate a prior parser's incorrect unit label; the retained numeric
        # is still the AWC JSON altim value and must be projected as hPa.
        con = sqlite3.connect(self.store.database)
        con.execute("UPDATE metar_value SET unit='inHg' WHERE field='altimeter_setting' AND report_id=(SELECT min(report_id) FROM metar_report)")
        con.commit()
        con.close()
        source_before = hashlib.sha256(self.store.database.read_bytes()).hexdigest()
        raw_before = {str(path.relative_to(self.store.root)): hashlib.sha256(path.read_bytes()).hexdigest()
                      for path in self.store.root.rglob("*") if path.is_file()}
        target = self.root / "analytics" / "metar-analytics.sqlite3"
        result = publish_metar_analytics(self.store.database, target)
        self.assertEqual(result["status"], "PASS")
        staging = target.parent / ".staging"
        self.assertEqual(stat.S_IMODE(staging.stat().st_mode), 0o700)
        self.assertEqual(list(staging.iterdir()), [])
        self.assertEqual(hashlib.sha256(self.store.database.read_bytes()).hexdigest(), source_before)
        raw_after = {str(path.relative_to(self.store.root)): hashlib.sha256(path.read_bytes()).hexdigest()
                     for path in self.store.root.rglob("*") if path.is_file()}
        self.assertEqual(raw_after, raw_before)
        con = sqlite3.connect(f"file:{target}?mode=ro", uri=True)
        con.execute("PRAGMA query_only=ON")
        try:
            self.assertEqual(con.execute("PRAGMA integrity_check").fetchone()[0], "ok")
            self.assertEqual(con.execute("SELECT count(*) FROM metar_observation").fetchone()[0], 3)
            repeated_report = con.execute("SELECT source_acquisition_count FROM (SELECT source_acquisition_count FROM metar_observation ORDER BY report_id LIMIT 1)").fetchone()[0]
            self.assertEqual(repeated_report, 3)
            self.assertEqual(con.execute("SELECT count(*) FROM metar_acquisition").fetchone()[0], 3)
            self.assertEqual(con.execute("SELECT count(*) FROM metar_observation WHERE wind_direction_state='VARIABLE'").fetchone()[0], 1)
            row = con.execute("SELECT wind_speed_knots,wind_speed_mps,altimeter_hpa,altimeter_field_unit FROM metar_observation WHERE wind_speed_knots IS NOT NULL LIMIT 1").fetchone()
            self.assertAlmostEqual(row[1], row[0] * KNOT_TO_MPS)
            self.assertEqual(row[3], "hPa")
            self.assertTrue(row[2] is None or 900 <= row[2] <= 1100)
            self.assertFalse(any(name in {"raw_path", "request_url", "error_detail"} for name, *_ in con.execute("PRAGMA table_info(metar_acquisition)")))
            self.assertEqual(con.execute("SELECT count(*) FROM metar_observation WHERE wind_gust_mps=0").fetchone()[0], 0)
        finally:
            con.close()

    def test_failed_publication_preserves_previous_valid_target(self):
        self.publish_fixture()
        target = self.root / "published.sqlite3"
        publish_metar_analytics(self.store.database, target)
        before = hashlib.sha256(target.read_bytes()).hexdigest()
        with self.assertRaises(FileNotFoundError):
            publish_metar_analytics(self.root / "missing.sqlite3", target)
        self.assertEqual(hashlib.sha256(target.read_bytes()).hexdigest(), before)

    def test_deployed_runner_layout_imports_without_pythonpath(self):
        self.publish_fixture()
        for line in (ROOT / "deploy/met004-payload.sha256").read_text().splitlines():
            digest, relative = line.split(maxsplit=1)
            actual = hashlib.sha256((ROOT / relative.strip()).read_bytes()).hexdigest()
            self.assertEqual(actual, digest, relative)
        install = self.root / "install"
        install.mkdir()
        shutil.copy2(ROOT / "deploy/sync_metar_analytics.py", install / "sync_metar_analytics.py")
        shutil.copy2(ROOT / "src/metar_analytics.py", install / "metar_analytics.py")
        env = os.environ.copy()
        env.pop("PYTHONPATH", None)
        target = self.root / "analytics.sqlite3"
        run = subprocess.run([sys.executable, str(install / "sync_metar_analytics.py"),
                              "--source", str(self.store.database), "--target", str(target)],
                             env=env, cwd=self.root, capture_output=True, text=True, check=False)
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertIn('"status": "PASS"', run.stdout)
        self.assertTrue(target.is_file())
        self.assertFalse((install / "cfi_aqm_sources").exists())
        self.assertFalse((install / "src").exists())

    def test_dashboard_json_and_sql_queries_run_against_synthetic_publication(self):
        self.publish_fixture()
        target = self.root / "analytics.sqlite3"
        publish_metar_analytics(self.store.database, target)
        dashboard = json.loads((ROOT / "grafana/dashboards/banja-luka-meteorological-reference.json").read_text())
        self.assertEqual(dashboard["uid"], "banja-luka-meteorological-reference")
        self.assertEqual(dashboard["refresh"], "5m")
        self.assertEqual(dashboard["time"]["from"], "now-24h")
        self.assertEqual(len(dashboard["panels"]), 19)
        datasource = (ROOT / "grafana/provisioning/datasources/cfi-aqm-metar.yaml").read_text()
        self.assertIn("cfi-aqm-metar-sqlite", datasource)
        self.assertIn("mode=ro&_pragma=query_only(1)", datasource)
        self.assertNotIn("/var/lib/cfi-aqm-meteo/reference.sqlite3", datasource)
        self.assertNotIn("/var/lib/cfi-aqm-meteo/raw", datasource)
        con = sqlite3.connect(f"file:{target}?mode=ro", uri=True)
        con.execute("PRAGMA query_only=ON")
        try:
            for p in dashboard["panels"]:
                self.assertEqual(p["datasource"]["uid"], "cfi-aqm-metar-sqlite")
                for target_spec in p.get("targets", []):
                    sql = target_spec["queryText"].replace("${__from}/1000", "0").replace("${__to}/1000", "9999999999")
                    sql = sql.replace("${__from}", "0").replace("${__to}", "9999999999000")
                    con.execute(sql).fetchall()
            trend = next(p for p in dashboard["panels"] if p["title"] == "Temperature and dew point (°C)")
            sql = trend["targets"][0]["queryText"].replace("${__from}/1000", "0").replace("${__to}/1000", "9999999999")
            temperature_rows = [row for row in con.execute(sql).fetchall() if row[1] == "Temperature"]
            self.assertEqual(len(temperature_rows), 2)
            self.assertIn((1798684200, "Temperature", 10.0), temperature_rows)
            with self.assertRaises(sqlite3.OperationalError):
                con.execute("INSERT INTO metar_acquisition VALUES('no-write','a','b',200,'parsed',NULL)")
        finally:
            con.close()


if __name__ == "__main__":
    unittest.main()
