import importlib.util
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "deploy"))
SPEC = importlib.util.spec_from_file_location("mcv002_audit", ROOT / "deploy" / "mcv002_data_quality_audit.py")
AUDIT = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(AUDIT)


class MCV002AuditTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name) / "analytics.sqlite3"
        conn = sqlite3.connect(self.path)
        conn.executescript("""
            CREATE TABLE sample_revision(sample_id INTEGER PRIMARY KEY,station_id TEXT,period TEXT,
              source_time_raw TEXT,source_time_local_order TEXT,first_seen_utc TEXT,source_time_utc TEXT);
            CREATE TABLE observation(sample_id INTEGER,field TEXT,raw_value TEXT,numeric_value REAL,
              PRIMARY KEY(sample_id,field));
            CREATE TABLE measurement_contract(station_id TEXT,field TEXT,confirmation_status TEXT,
              measurement_unit TEXT,averaging_period TEXT,PRIMARY KEY(station_id,field));
            CREATE TABLE acquisition(acquisition_id TEXT PRIMARY KEY,requested_at_utc TEXT,completed_at_utc TEXT);
            CREATE TABLE sample_acquisition(sample_id INTEGER,acquisition_id TEXT);
        """)
        sid = 1
        for station, vals in (("bl-borik", (10, 12, 0)), ("bl-centar", (20, 22, 0)), ("bl-paprikovac", (30, 32, 0))):
            for index, (temp, speed, direction) in enumerate(zip(vals, (0, 0, 1), (90, 180, 270))):
                source = f"31-12-2026 0{index}:00:00"
                source_order = f"2026-12-31 0{index}:00:00"
                first = f"2026-12-31T0{index}:00:10Z"
                conn.execute("INSERT INTO sample_revision VALUES(?,?,?,?,?,?,NULL)",
                             (sid, station, "current", source, source_order, first))
                for field, raw, numeric in (("temperature", str(temp), temp), ("wind_speed", str(speed), speed),
                                            ("wind_direction", str(direction), direction),
                                            ("NO2", "", None)):
                    conn.execute("INSERT INTO observation VALUES(?,?,?,?)", (sid, field, raw, numeric))
                conn.execute("INSERT INTO acquisition VALUES(?,?,?)", (f"a{sid}", first, first))
                conn.execute("INSERT INTO sample_acquisition VALUES(?,?)", (sid, f"a{sid}"))
                sid += 1
        # Reacquisition/revision of an existing source slot: latest value wins.
        conn.execute("INSERT INTO sample_revision VALUES(99,'bl-borik','current','31-12-2026 00:00:00',"
                     "'2026-12-31 00:00:00','2026-12-31T01:00:00Z',NULL)")
        conn.execute("INSERT INTO observation VALUES(99,'temperature','11',11)")
        conn.execute("INSERT INTO observation VALUES(99,'wind_speed','0',0)")
        conn.execute("INSERT INTO observation VALUES(99,'wind_direction','90',90)")
        conn.execute("INSERT INTO observation VALUES(99,'NO2','',NULL)")
        conn.execute("INSERT INTO acquisition VALUES('a99','2026-12-31T01:00:00Z','2026-12-31T01:00:01Z')")
        conn.execute("INSERT INTO sample_acquisition VALUES(99,'a99')")
        conn.commit()
        conn.close()

    def tearDown(self):
        self.temp.cleanup()

    def test_statistics_deduplicate_source_slots_and_compare_stations(self):
        result = AUDIT.audit_database(self.path)
        self.assertEqual(result["sqlite_integrity_check"], "ok")
        borik_temp = next(item for item in result["field_assessment"]
                          if item["station_id"] == "bl-borik" and item["field"] == "temperature")
        self.assertEqual(borik_temp["source_slots"], 3)
        self.assertEqual(borik_temp["acquired_revisions"], 4)
        self.assertEqual(borik_temp["distribution"]["n"], 3)
        self.assertAlmostEqual(borik_temp["distribution"]["mean"], 23 / 3)
        matched = next(item for item in result["cross_station_same_source_label_pairs"]
                       if item["field"] == "temperature" and item["station_a"] == "bl-borik"
                       and item["station_b"] == "bl-centar")
        self.assertEqual(matched["exact_source_label_pairs"], 3)
        self.assertGreater(matched["pearson_r"], 0.99)

    def test_zero_speed_direction_and_missing_values_are_reported(self):
        result = AUDIT.audit_database(self.path)
        borik_wind = next(item for item in result["wind_direction_during_zero_speed"]
                          if item["station_id"] == "bl-borik" and item["period_slot"] == "current")
        self.assertEqual(borik_wind["zero_speed_observations"], 2)
        self.assertEqual(borik_wind["with_numeric_direction"], 2)
        borik_no2 = next(item for item in result["field_assessment"]
                         if item["station_id"] == "bl-borik" and item["field"] == "NO2")
        self.assertEqual(borik_no2["missing_count"], 3)
        self.assertEqual(borik_no2["contract_status"], None)
        self.assertTrue(result["mcv001_timestamp_audit"]["periods"])

    def test_database_is_opened_read_only(self):
        conn = sqlite3.connect(f"{self.path.resolve().as_uri()}?mode=ro", uri=True)
        try:
            with self.assertRaises(sqlite3.OperationalError):
                conn.execute("DELETE FROM sample_revision")
        finally:
            conn.close()


if __name__ == "__main__":
    unittest.main()
