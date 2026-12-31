from __future__ import annotations

import hashlib
import datetime as dt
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
PRODUCTION_FIXTURE = ROOT / "fixtures/metar/lqbk.production-2026-12-31T1830Z.json"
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

    def test_latest_wind_state_matches_exact_latest_report(self):
        self.publish_fixture()
        target = self.root / "direction-analytics.sqlite3"
        dashboard = json.loads((ROOT / "grafana/dashboards/banja-luka-meteorological-reference.json").read_text())
        direction_query = next(p for p in dashboard["panels"] if p["id"] == 7)["targets"][0]["queryText"]
        report_query = next(p for p in dashboard["panels"] if p["id"] == 19)["targets"][0]["queryText"]

        def assert_latest(expected_state, expected_token):
            publish_metar_analytics(self.store.database, target)
            con = sqlite3.connect(target)
            try:
                state = con.execute(direction_query).fetchone()[0]
                report = con.execute(report_query).fetchone()[1]
            finally:
                con.close()
            self.assertEqual(state, expected_state)
            if expected_token:
                self.assertIn(expected_token, report)

        assert_latest(-1.0, "VRB02KT")

        template = json.loads(self.body)[0]
        def add_report(acq_id, epoch, raw, wind_direction, wind_speed):
            item = dict(template)
            item.update({"obsTime": epoch,
                         "reportTime": f"2026-12-31 {dt.datetime.fromtimestamp(epoch, dt.timezone.utc):%H:%M:%S}.000Z",
                         "receiptTime": f"2026-12-31 {dt.datetime.fromtimestamp(epoch, dt.timezone.utc):%H:%M:%S}.000Z",
                         "rawOb": raw, "wdir": wind_direction, "wspd": wind_speed})
            response = self.response(acq_id, json.dumps([item], separators=(",", ":")).encode())
            self.store.record(response, PLAN, self.adapter.parse(response))
            return assert_latest

        add_report("aq-numeric", 1798686000, "METAR LQBK 310300Z 26005KT CAVOK 09/03 Q1013", 260, 5)
        assert_latest(260.0, "26005KT")
        add_report("aq-calm", 1798686900, "METAR LQBK 310315Z 00000KT CAVOK 09/03 Q1013", 0, 0)
        assert_latest(-2.0, "00000KT")
        add_report("aq-unreported", 1798687800, "METAR LQBK 310330Z CAVOK 09/03 Q1013", None, None)
        assert_latest(-3.0, "310330Z")
        add_report("aq-undecoded", 1798688700, "METAR LQBK 310345Z 18005KT CAVOK 09/03 Q1013", None, 5)
        assert_latest(-4.0, "18005KT")

    def test_supplied_production_metar_direction_and_missing_gust_render_contract(self):
        response = self.response("aq-production-fixture", PRODUCTION_FIXTURE.read_bytes())
        reports = self.adapter.parse(response)
        self.assertEqual(len(reports), 1)
        self.assertEqual(reports[0].source_time_raw, 1798741800)
        self.assertEqual(reports[0].wind_direction_deg_from_true_north, 180)
        self.assertIsNone(reports[0].wind_gust_knots)
        self.store.record(response, PLAN, reports)
        target = self.root / "production-fixture-analytics.sqlite3"
        publish_metar_analytics(self.store.database, target)
        dashboard = json.loads((ROOT / "grafana/dashboards/banja-luka-meteorological-reference.json").read_text())
        direction_panel = next(p for p in dashboard["panels"] if p["id"] == 7)
        gust_panel = next(p for p in dashboard["panels"] if p["id"] == 5)
        con = sqlite3.connect(target)
        try:
            direction_value = con.execute(direction_panel["targets"][0]["queryText"]).fetchone()[0]
            gust_row = con.execute(gust_panel["targets"][0]["queryText"]).fetchone()
            latest_report = con.execute(next(p for p in dashboard["panels"] if p["id"] == 19)["targets"][0]["queryText"]).fetchone()
            self.assertEqual(direction_value, 180.0)
            self.assertIsNotNone(gust_row)
            self.assertIsNone(gust_row[0])
            self.assertEqual(gust_panel["fieldConfig"]["defaults"]["noValue"], "NOT REPORTED")
            self.assertEqual(latest_report[0], "2026-12-31T18:30:00+00:00")
            self.assertEqual(latest_report[1], "METAR LQBK 311830Z 18015KT CAVOK 16/05 Q1004 NOSIG")
            direction_map = direction_panel["fieldConfig"]["defaults"]["mappings"][0]["options"]
            self.assertEqual(direction_map["180"]["text"], "180° S")
        finally:
            con.close()

    def test_dashboard_json_and_sql_queries_run_against_synthetic_publication(self):
        self.publish_fixture()
        target = self.root / "analytics.sqlite3"
        publish_metar_analytics(self.store.database, target)
        dashboard = json.loads((ROOT / "grafana/dashboards/banja-luka-meteorological-reference.json").read_text())
        self.assertEqual(dashboard["uid"], "banja-luka-meteorological-reference")
        self.assertEqual(dashboard["refresh"], "5m")
        self.assertEqual(dashboard["time"]["from"], "now-24h")
        self.assertEqual(len(dashboard["panels"]), 19)
        dashboard_digest, dashboard_path = (ROOT / "deploy/met004-fix02-dashboard.sha256").read_text().split(maxsplit=1)
        self.assertEqual(hashlib.sha256((ROOT / dashboard_path.strip()).read_bytes()).hexdigest(), dashboard_digest)
        panels = dashboard["panels"]
        for panel in panels:
            pos = panel["gridPos"]
            self.assertGreater(pos["w"], 0)
            self.assertGreater(pos["h"], 0)
            self.assertGreaterEqual(pos["x"], 0)
            self.assertGreaterEqual(pos["y"], 0)
            self.assertLessEqual(pos["x"] + pos["w"], 24, panel["title"])
        for index, left in enumerate(panels):
            a = left["gridPos"]
            for right in panels[index + 1:]:
                b = right["gridPos"]
                overlaps = a["x"] < b["x"] + b["w"] and b["x"] < a["x"] + a["w"] and a["y"] < b["y"] + b["h"] and b["y"] < a["y"] + a["h"]
                self.assertFalse(overlaps, f"panel overlap: {left['title']} / {right['title']}")
        cards = [p for p in panels if 1 <= p["id"] <= 8]
        self.assertEqual([(p["gridPos"]["x"], p["gridPos"]["y"]) for p in cards],
                         [(0, 0), (6, 0), (12, 0), (18, 0), (0, 4), (6, 4), (12, 4), (18, 4)])
        series = [p for p in panels if p["type"] == "timeseries"]
        self.assertEqual(len(series), 4)
        self.assertTrue(all(p["gridPos"]["w"] == 12 for p in series))
        self.assertEqual([p["fieldConfig"]["defaults"].get("unit") for p in panels if p["title"] == "Latest RH (derived)" or p["title"] == "Relative humidity (derived)"], ["percent", "percent"])
        self.assertTrue(all(p["options"]["colorMode"] == "none" for p in panels if p["type"] == "stat"))
        timestamp_panel = next(p for p in panels if p["id"] == 8)
        self.assertIn("dateTimeAsIso", json.dumps(timestamp_panel["fieldConfig"]["overrides"]))
        notice = next(p for p in panels if p["id"] == 20)
        self.assertIn("not a city-wide meteorological average", notice["options"]["content"])
        datasource = (ROOT / "grafana/provisioning/datasources/cfi-aqm-metar.yaml").read_text()
        self.assertIn("cfi-aqm-metar-sqlite", datasource)
        self.assertIn("mode=ro&_pragma=query_only(1)", datasource)
        self.assertNotIn("/var/lib/cfi-aqm-meteo/reference.sqlite3", datasource)
        self.assertNotIn("/var/lib/cfi-aqm-meteo/raw", datasource)
        con = sqlite3.connect(f"file:{target}?mode=ro", uri=True)
        con.execute("PRAGMA query_only=ON")
        try:
            for p in dashboard["panels"]:
                if p.get("targets"):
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
            timestamp_panel = next(p for p in panels if p["id"] == 8)
            timestamp_sql = timestamp_panel["targets"][0]["queryText"]
            timestamp_row = con.execute(timestamp_sql).fetchone()
            self.assertEqual(timestamp_row[0], 1798685100 * 1000)
            self.assertIsInstance(timestamp_row[1], int)
            direction_panel = next(p for p in panels if p["id"] == 7)
            latest_direction = con.execute(direction_panel["targets"][0]["queryText"]).fetchone()[0]
            self.assertEqual(latest_direction, -1.0)
            direction_mapping = next(p for p in panels if p["id"] == 7)["fieldConfig"]["defaults"]["mappings"][0]["options"]
            self.assertEqual(direction_mapping["-1"]["text"], "VARIABLE")
            latest_report = con.execute(next(p for p in panels if p["id"] == 19)["targets"][0]["queryText"]).fetchone()[1]
            self.assertIn("VRB02KT", latest_report)
            with self.assertRaises(sqlite3.OperationalError):
                con.execute("INSERT INTO metar_acquisition VALUES('no-write','a','b',200,'parsed',NULL)")
        finally:
            con.close()


if __name__ == "__main__":
    unittest.main()
