import json
import sqlite3
import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from cfi_aqm_viz003 import (  # noqa: E402
    Observation, consolidated_eaqi, eaqi_category, scalar_aggregate,
    station_eaqi, wind_direction_average,
)


class Viz003CalculationTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 12, 31, 12, tzinfo=timezone.utc)

    def obs(self, sample, station, value, *, field="PM2.5", minutes=0, status="CONFIRMED", unit="ug/m3", period="1h"):
        return Observation(sample, station, field, value, self.now - timedelta(minutes=minutes), unit, period, status)

    def test_scalar_equal_station_weight_dedupe_stale_and_counts(self):
        rows = [self.obs(1, "bl-borik", 10), self.obs(1, "bl-borik", 99),
                self.obs(2, "bl-centar", 20), self.obs(3, "bl-paprikovac", 100, minutes=61),
                self.obs(4, "bl-borik", 7, field="PM10")]
        result = scalar_aggregate(rows, field="PM2.5", now=self.now, max_age=timedelta(hours=1), unit="ug/m3", averaging_period="1h")
        self.assertEqual(result, {"value": 15.0, "station_count": 2, "status": "multi-station mean"})
        one = scalar_aggregate(rows[:1], field="PM2.5", now=self.now, max_age=timedelta(hours=1), unit="ug/m3", averaging_period="1h")
        self.assertEqual(one["status"], "single-station observation")
        unknown = scalar_aggregate([self.obs(7, "bl-borik", 8, status="UNCONFIRMED")], field="PM2.5", now=self.now, max_age=timedelta(hours=1), unit="ug/m3", averaging_period="1h")
        self.assertEqual(unknown["status"], "NOT ASSESSED")

    def test_scalar_requires_exact_source_time_cohort(self):
        rows = [self.obs(1, "bl-borik", 10), self.obs(2, "bl-centar", 20, minutes=5)]
        result = scalar_aggregate(rows, field="PM2.5", now=self.now, max_age=timedelta(hours=1), unit="ug/m3", averaging_period="1h")
        self.assertEqual(result["station_count"], 1)
        rows.extend([self.obs(3, "bl-borik", 11, minutes=1), self.obs(4, "bl-centar", 21, minutes=1)])
        result = scalar_aggregate(rows, field="PM2.5", now=self.now, max_age=timedelta(hours=1), unit="ug/m3", averaging_period="1h")
        self.assertEqual(result["value"], 10)
        self.assertEqual(result["station_count"], 1)

    def test_wind_vector_average_wrap_calm_and_cancellation(self):
        self.assertAlmostEqual(wind_direction_average([(350, 1), (10, 1)]), 0, places=7)
        self.assertIsNone(wind_direction_average([(0, 0), (None, 3)]))
        self.assertIsNone(wind_direction_average([(90, 1), (270, 1)]))

    def test_eaqi_boundaries_and_evidence_gate(self):
        for pollutant, thresholds in {
            "PM2.5": (5, 15, 50, 90, 140), "PM10": (15, 45, 120, 195, 270),
            "O3": (60, 100, 120, 160, 180), "NO2": (10, 25, 60, 100, 150),
            "SO2": (20, 40, 125, 190, 275),
        }.items():
            expected = ("Good", "Fair", "Moderate", "Poor", "Very poor")
            for threshold, category in zip(thresholds, expected):
                self.assertEqual(eaqi_category(pollutant, threshold), category)
            self.assertEqual(eaqi_category(pollutant, thresholds[-1] + 0.01), "Extremely poor")
        unassessed = station_eaqi({"PM2.5": 99, "NO2": 2, "O3": 3}, station_type="background", contracts_confirmed=False, source_periods_confirmed=False, source_time_valid=False)
        self.assertEqual(unassessed["category"], "NOT ASSESSED")
        insufficient = station_eaqi({"PM2.5": 4, "NO2": 2}, station_type="background", contracts_confirmed=True, source_periods_confirmed=True, source_time_valid=True)
        self.assertEqual(insufficient["category"], "NOT ASSESSED")
        worst = consolidated_eaqi([{"category": "Good"}, {"category": "Poor"}, {"category": "NOT ASSESSED"}])
        self.assertEqual((worst["category"], worst["station_count"]), ("Poor", 2))
        self.assertEqual(consolidated_eaqi([unassessed])["category"], "NOT ASSESSED")


class DashboardQueryTests(unittest.TestCase):
    def test_json_contract_and_all_queries_on_representative_sqlite(self):
        path = ROOT / "grafana/dashboards/banja-luka-city-overview.json"
        dashboard = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(dashboard["uid"], "banja-luka-city-overview")
        self.assertEqual(dashboard["title"], "CFI-AQM — Banja Luka City Overview")
        self.assertEqual(dashboard["refresh"], "5m")
        self.assertEqual(dashboard["time"]["from"], "now-24h")
        self.assertEqual(dashboard["templating"]["list"][0]["multi"], True)
        self.assertEqual(dashboard["templating"]["list"][0]["includeAll"], True)
        status_panels = [panel for panel in dashboard["panels"] if panel["type"] == "text"]
        self.assertTrue(any("NOT ASSESSED" in panel["options"]["content"] for panel in status_panels))
        conn = sqlite3.connect(":memory:")
        conn.executescript("""
            CREATE TABLE sample_revision(sample_id INTEGER PRIMARY KEY,station_id TEXT,period TEXT,source_time_raw TEXT,first_seen_utc TEXT,source_time_utc TEXT,source_time_status TEXT,source_time_local_order TEXT,payload_digest TEXT);
            CREATE TABLE observation(sample_id INTEGER,field TEXT,raw_value TEXT,numeric_value REAL,unit TEXT,PRIMARY KEY(sample_id,field));
            CREATE TABLE measurement_contract(station_id TEXT,station_label TEXT,field TEXT,measurement_unit TEXT,averaging_period TEXT,confirmation_status TEXT,supporting_source_reference TEXT,verification_date TEXT,notes TEXT,PRIMARY KEY(station_id,field));
            INSERT INTO sample_revision VALUES(1,'bl-borik','current','31-12-2026 12:00:00','2026-12-31T12:00:02+00:00',NULL,'timezone_unconfirmed','2026-12-31 12:00:00','abc');
            INSERT INTO sample_revision VALUES(2,'bl-centar','current','31-12-2026 12:00:00','2026-12-31T12:00:03+00:00',NULL,'timezone_unconfirmed','2026-12-31 12:00:00','def');
            INSERT INTO observation VALUES(1,'temperature','8.1',8.1,NULL);
            INSERT INTO observation VALUES(1,'PM2.5','11',11,NULL);
            INSERT INTO observation VALUES(2,'humidity','60',60,NULL);
            INSERT INTO measurement_contract VALUES('bl-borik','Borik','temperature',NULL,NULL,'UNCONFIRMED','test','2026-12-31','test');
        """)
        for panel in dashboard["panels"]:
            for target in panel.get("targets", []):
                self.assertEqual(target["datasource"]["uid"], "cfi-aqm-sqlite")
                query = target.get("queryText") or target.get("rawQueryText")
                self.assertTrue(query)
                query = query.replace("${station:sqlstring}", "'bl-borik','bl-centar','bl-paprikovac'")
                try:
                    results = conn.execute(query).fetchall()
                except sqlite3.Error as exc:
                    self.fail(f"panel {panel['id']} SQL failed: {exc}\n{query}")
                if panel["type"] == "stat":
                    self.assertEqual(len(results), 1, f"Stat panel {panel['id']} must return one field row")
                    self.assertTrue(all(value is None or isinstance(value, (int, float)) for value in results[0]),
                                    f"Stat panel {panel['id']} must return numeric/null data, not status strings")
                if panel["id"] == 2:
                    self.assertEqual({row[0] for row in results}, {"Borik", "Centar", "Paprikovac"})
                    pollutant_row = next(row for row in results if row[0] == "Borik" and row[2] == "PM2.5")
                    self.assertIn("µg/m³ (provisional source UI cue; period unconfirmed)", pollutant_row[4])
                    for station_filter, expected_stations in [
                        ("'bl-borik'", {"Borik"}),
                        ("'bl-borik','bl-centar'", {"Borik", "Centar"}),
                    ]:
                        filtered = query.replace("'bl-borik','bl-centar','bl-paprikovac'", station_filter)
                        filtered_rows = conn.execute(filtered).fetchall()
                        self.assertEqual({row[0] for row in filtered_rows}, expected_stations)
                if panel["id"] == 100:
                    self.assertEqual(results, [(8.1,)])
                    self.assertEqual(panel["fieldConfig"]["defaults"]["noValue"], "NO VALID OBSERVATION")
                    self.assertIn("unit unconfirmed", panel["title"])
                if panel["id"] == 104:
                    self.assertEqual(results, [(11.0,)])
                    self.assertIn("UI unit µg/m³; period unconfirmed", panel["title"])
                if panel["id"] == 107:
                    self.assertEqual(results, [(60.0,)])
                if panel["id"] == 112:
                    self.assertEqual(results, [(None,)])


if __name__ == "__main__":
    unittest.main()
