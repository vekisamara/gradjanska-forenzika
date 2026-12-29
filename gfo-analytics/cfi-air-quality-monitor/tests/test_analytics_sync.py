import importlib.util
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path


SCRIPT = Path(__file__).parents[1] / "deploy" / "sync_analytics.py"
spec = importlib.util.spec_from_file_location("sync_analytics", SCRIPT)
syncmod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(syncmod)


class AnalyticsSyncTests(unittest.TestCase):
    def test_sanitized_atomic_snapshot_preserves_lineage_and_source(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source, target = root / "source.db", root / "analytics.db"
            c = sqlite3.connect(source)
            c.executescript("""
            CREATE TABLE acquisition(acquisition_id TEXT,source_id TEXT,requested_at_utc TEXT,completed_at_utc TEXT,http_status INTEGER,content_type TEXT,byte_count INTEGER,sha256 TEXT,raw_path TEXT,collector_version TEXT,validation_status TEXT,error TEXT);
            CREATE TABLE sample_revision(sample_id INTEGER,station_id TEXT,period TEXT,source_time_raw TEXT,payload_digest TEXT,parser_version TEXT,first_seen_utc TEXT);
            CREATE TABLE observation(sample_id INTEGER,field TEXT,raw_value TEXT,numeric_value REAL,unit TEXT);
            CREATE TABLE sample_acquisition(sample_id INTEGER,acquisition_id TEXT);
            CREATE TABLE event(event_id TEXT,detail_json TEXT);
            INSERT INTO acquisition VALUES('a1','src','2026-12-29T10:00:00Z','2026-12-29T10:00:01Z',200,'application/json',10,'h','raw/private.json','0.2','valid',NULL);
            INSERT INTO sample_revision VALUES(7,'bl-borik','current','29-12-2026 11:00:00','digest','0.2','2026-12-29T10:00:01Z');
            INSERT INTO observation VALUES(7,'PM2.5','12.5',12.5,'µg/m³');
            INSERT INTO sample_acquisition VALUES(7,'a1');
            INSERT INTO event VALUES('e1','private detail');
            """)
            c.commit(); c.close()
            result = syncmod.sync(source, target)
            self.assertTrue(result["ok"])
            self.assertEqual(result["counts"]["sample_revision"], 1)
            c = sqlite3.connect(target)
            self.assertEqual(c.execute("SELECT sample_id,payload_digest FROM sample_revision").fetchone(), (7, "digest"))
            self.assertEqual(c.execute("SELECT source_time_status FROM sample_revision").fetchone()[0], "unambiguous_local_time")
            self.assertEqual(c.execute("SELECT numeric_value FROM observation").fetchone()[0], 12.5)
            names = {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            self.assertNotIn("event", names)
            self.assertNotIn("raw_path", {r[1] for r in c.execute("PRAGMA table_info(acquisition)")})
            self.assertEqual(c.execute("PRAGMA integrity_check").fetchone()[0], "ok")
            c.close()
            self.assertEqual(sqlite3.connect(source).execute("SELECT count(*) FROM event").fetchone()[0], 1)
            for dashboard in (SCRIPT.parents[1] / "grafana" / "dashboards").glob("*.json"):
                definition = json.loads(dashboard.read_text())
                for panel in definition["panels"]:
                    for target_query in panel.get("targets", []):
                        sql = target_query.get("rawSql")
                        if not sql:
                            continue
                        sql = sql.replace("$station", "'bl-borik','bl-centar','bl-paprikovac'")
                        sql = sql.replace("${__from}", "1798580000000").replace("${__to}", "1798670000000")
                        c = sqlite3.connect(target)
                        c.execute(sql).fetchall()
                        c.close()

    def test_dst_ambiguity_and_nonexistent_times_are_not_invented(self):
        self.assertEqual(syncmod.classify_source_time("25-10-2026 02:30:00"), (None, "ambiguous_local_time"))
        self.assertEqual(syncmod.classify_source_time("29-03-2026 02:30:00"), (None, "nonexistent_local_time"))


if __name__ == "__main__":
    unittest.main()
