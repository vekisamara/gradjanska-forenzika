import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

from src.cfi_aqm import classify_local_time, collect, parse_payload, verify

FIXTURE = Path(__file__).parents[1] / "fixtures" / "synthetic-blaq.json"

class Response:
    status = 200
    headers = {"Content-Type": "application/json"}
    def __init__(self, body): self.body = body
    def __enter__(self): return self
    def __exit__(self, *args): pass
    def read(self, n): return self.body[:n]

class CollectorTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.root=Path(self.tmp.name)
        self.body=FIXTURE.read_bytes()
    def tearDown(self): self.tmp.cleanup()
    def test_fixture_periods_cyrillic_null_and_zero(self):
        rows=parse_payload(self.body)
        self.assertEqual(len(rows),9)
        self.assertEqual({x[1] for x in rows},{"Центар","Паприковац","Борик"})
        self.assertEqual([x[2] for x in rows[:3]],["current","previous_hour","previous_day"])
        self.assertIsNone(rows[0][4][7]); self.assertEqual(rows[0][4][9],"0")
    def test_same_reading_deduplicates_but_each_acquisition_is_kept(self):
        opener=Mock(return_value=Response(self.body))
        a=collect(self.root,self.root/"db.sqlite",opener=opener)
        b=collect(self.root,self.root/"db.sqlite",opener=opener)
        import sqlite3
        c=sqlite3.connect(self.root/"db.sqlite")
        self.assertEqual(c.execute("select count(*) from acquisition").fetchone()[0],2)
        self.assertEqual(c.execute("select count(*) from sample_revision").fetchone()[0],9)
        self.assertEqual(c.execute("select count(*) from sample_acquisition").fetchone()[0],18)
        c.close(); self.assertEqual(a["sha256"],hashlib.sha256(self.body).hexdigest()); self.assertEqual(b["validation"],"valid")
    def test_changed_sample_creates_revision(self):
        obj=json.loads(self.body); obj["stations"][0]["series"][0]["cells"][5]="99"
        collect(self.root,self.root/"db.sqlite",opener=Mock(return_value=Response(self.body)))
        collect(self.root,self.root/"db.sqlite",opener=Mock(return_value=Response(json.dumps(obj,ensure_ascii=False).encode())))
        import sqlite3
        c=sqlite3.connect(self.root/"db.sqlite")
        self.assertEqual(c.execute("select count(*) from sample_revision where station_id='bl-centar' and period='current'").fetchone()[0],2); c.close()
    def test_schema_mismatch_archives_raw_without_normalizing(self):
        obj=json.loads(self.body); obj["stations"].pop()
        result=collect(self.root,self.root/"db.sqlite",opener=Mock(return_value=Response(json.dumps(obj,ensure_ascii=False).encode())))
        self.assertEqual(result["validation"],"invalid_payload"); self.assertTrue(result["sha256"])
        import sqlite3
        c=sqlite3.connect(self.root/"db.sqlite"); self.assertEqual(c.execute("select count(*) from sample_revision").fetchone()[0],0); c.close()
    def test_invalid_json_and_http_error_are_logged(self):
        from urllib.error import HTTPError
        collect(self.root,self.root/"db.sqlite",opener=Mock(return_value=Response(b"not-json")))
        result=collect(self.root,self.root/"db.sqlite",opener=Mock(side_effect=HTTPError("url",503,"busy",{},None)))
        self.assertEqual(result["validation"],"fetch_error")
        import sqlite3
        c=sqlite3.connect(self.root/"db.sqlite"); self.assertEqual(c.execute("select count(*) from acquisition").fetchone()[0],2); c.close()
    def test_hash_verifier_detects_tampering(self):
        collect(self.root,self.root/"db.sqlite",opener=Mock(return_value=Response(self.body)))
        self.assertTrue(verify(self.root,self.root/"db.sqlite")["ok"])
        blob=next((self.root/"raw").rglob("*.json")); blob.write_bytes(b"altered")
        self.assertFalse(verify(self.root,self.root/"db.sqlite")["ok"])
    def test_dst_ambiguous_and_nonexistent_times_do_not_get_fake_utc(self):
        self.assertEqual(classify_local_time("25-10-2026 02:30:00")["status"],"ambiguous_local_time")
        self.assertEqual(classify_local_time("29-03-2026 02:30:00")["status"],"nonexistent_local_time")
        self.assertEqual(classify_local_time("29-12-2026 20:59:00")["status"],"unambiguous_local_time")
    def test_raw_write_error_is_recorded(self):
        from unittest.mock import patch
        with patch("src.cfi_aqm.os.open",side_effect=OSError("disk full")):
            result=collect(self.root,self.root/"db.sqlite",opener=Mock(return_value=Response(self.body)))
        self.assertEqual(result["validation"],"invalid_payload")
        self.assertIn("disk full",result["error"])
        import sqlite3
        c=sqlite3.connect(self.root/"db.sqlite"); self.assertEqual(c.execute("select count(*) from acquisition").fetchone()[0],1); c.close()
    def test_status_warns_for_old_source_measurement(self):
        from src.cfi_aqm import status
        collect(self.root,self.root/"db.sqlite",opener=Mock(return_value=Response(self.body)))
        result=status(self.root/"db.sqlite")
        self.assertTrue(any(x.startswith("stale_current_measurement_over_15_minutes:") for x in result["warnings"]))

if __name__=="__main__": unittest.main()
