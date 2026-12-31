import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "deploy"))
from mcv001_timestamp_audit import audit  # noqa: E402


class TimestampAuditTests(unittest.TestCase):
    def test_read_only_aggregate_compares_hypotheses_and_flags_dst(self):
        with tempfile.TemporaryDirectory() as directory:
            db = Path(directory) / "fixture.sqlite3"
            conn = sqlite3.connect(db)
            conn.executescript("CREATE TABLE sample_revision(period TEXT,source_time_raw TEXT,first_seen_utc TEXT);")
            conn.executemany("INSERT INTO sample_revision VALUES(?,?,?)", [
                ("current", "31-12-2026 02:56:00", "2026-12-31T01:57:40+00:00"),
                ("current", "29-03-2026 02:30:00", "2026-03-29T01:31:00+00:00"),
                ("previous_hour", "bad timestamp", "2026-12-31T02:00:00+00:00"),
            ])
            conn.commit(); conn.close()
            result = audit(db)
            current = result["periods"]["current"]
            self.assertEqual(current["parseable"], 2)
            self.assertEqual(current["nonexistent_if_sarajevo"], 1)
            self.assertEqual(current["delta_if_source_label_is_utc"]["median_seconds"], -3520.0)
            self.assertEqual(current["delta_if_source_label_is_europe_sarajevo"]["median_seconds"], 100.0)
            self.assertEqual(result["periods"]["previous_hour"]["unparsed"], 1)
            self.assertTrue(result["timezone_tests_are_hypotheses"])
            conn = sqlite3.connect(db)
            self.assertEqual(conn.execute("SELECT count(*) FROM sample_revision").fetchone()[0], 3)
            conn.close()


if __name__ == "__main__":
    unittest.main()
