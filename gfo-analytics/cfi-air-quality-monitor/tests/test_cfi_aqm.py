import hashlib
import json
import shutil
import subprocess
import tempfile
import unittest
import datetime as dt
from pathlib import Path
from unittest.mock import Mock

from src.cfi_aqm import atomic_bytes, classify_local_time, collect, daily, parse_payload, retry_after_seconds, status, verify
from deploy.verify_migration import compare_migrations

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
    def test_archive_verifier_detects_unreferenced_blob(self):
        collect(self.root,self.root/"db.sqlite",opener=Mock(return_value=Response(self.body)))
        extra=self.root/"raw"/"aa"; extra.mkdir(parents=True); (extra/("a"*64+".json")).write_bytes(b"orphan")
        result=verify(self.root,self.root/"db.sqlite")
        self.assertTrue(any(x["issue"]=="unreferenced_blob" for x in result["errors"]))
    def test_atomic_write_failure_leaves_no_final_or_temp_file(self):
        from unittest.mock import patch
        target=self.root/"raw"/"ab"/("a"*64+".json")
        with patch("src.cfi_aqm.os.write",side_effect=OSError("disk full")):
            with self.assertRaises(OSError): atomic_bytes(target,b"complete")
        self.assertFalse(target.exists()); self.assertEqual(list(target.parent.iterdir()),[])
    def test_atomic_write_retries_short_writes_until_complete(self):
        import os
        from unittest.mock import patch
        target=self.root/"blob.json"; real_write=os.write
        def partial(fd,view): return real_write(fd,view[:2])
        with patch("src.cfi_aqm.os.write",side_effect=partial): atomic_bytes(target,b"complete-payload")
        self.assertEqual(target.read_bytes(),b"complete-payload")
    def test_rate_limit_retry_after_prevents_followup_request(self):
        from email.message import Message
        from urllib.error import HTTPError
        headers=Message(); headers["Retry-After"]="1800"
        opener=Mock(side_effect=HTTPError("url",429,"limited",headers,None))
        first=collect(self.root,self.root/"db.sqlite",opener=opener)
        second=collect(self.root,self.root/"db.sqlite",opener=opener)
        self.assertEqual(first["validation"],"rate_limited"); self.assertEqual(first["retry_after_seconds"],1800)
        self.assertEqual(second["validation"],"rate_limited"); self.assertEqual(opener.call_count,1)
        self.assertTrue(any(x=="acquisition_interrupted:rate_limited" for x in status(self.root/"db.sqlite",self.root)["warnings"]))
    def test_status_warns_when_disk_is_low(self):
        from unittest.mock import patch
        collect(self.root,self.root/"db.sqlite",opener=Mock(return_value=Response(self.body)))
        usage=type("Usage",(),{"free":100,"total":10000})()
        with patch("src.cfi_aqm.shutil.disk_usage",return_value=usage): result=status(self.root/"db.sqlite",self.root)
        self.assertIn("low_disk_space",result["warnings"])
    def test_collector_pauses_before_network_when_disk_is_low(self):
        from unittest.mock import patch
        opener=Mock(return_value=Response(self.body)); usage=type("Usage",(),{"free":100,"total":10000})()
        with patch("src.cfi_aqm.shutil.disk_usage",return_value=usage): result=collect(self.root,self.root/"db.sqlite",opener=opener)
        self.assertEqual(result["validation"],"storage_error"); opener.assert_not_called()
    def test_daily_manifest_and_station_coverage(self):
        collect(self.root,self.root/"db.sqlite",opener=Mock(return_value=Response(self.body)))
        today=dt.datetime.now(dt.timezone.utc).date(); day=today.isoformat()
        result=daily(self.root,self.root/"db.sqlite",day)
        manifest=json.loads((self.root/"manifests"/f"{day}.json").read_text())
        report=json.loads((self.root/"reports"/f"coverage_{day}.json").read_text())
        self.assertEqual(result["acquisitions_today"],1)
        self.assertEqual(manifest["day_status"],"in_progress"); self.assertEqual(report["utc_date"],day)
        self.assertEqual(manifest["raw_archive"]["blob_count"],1)
        self.assertEqual(result["manifest_sha256"],hashlib.sha256((self.root/"manifests"/f"{day}.json").read_bytes()).hexdigest())
        self.assertEqual(result["coverage_sha256"],hashlib.sha256((self.root/"reports"/f"coverage_{day}.json").read_bytes()).hexdigest())
        self.assertEqual(set(report["stations"]),{"bl-borik","bl-centar","bl-paprikovac"})
        self.assertEqual(report["stations"]["bl-borik"]["periods"]["current"]["normalized_revisions"],1)
        daily(self.root,self.root/"db.sqlite")
        prior=(today-dt.timedelta(days=1)).isoformat()
        self.assertEqual(json.loads((self.root/"manifests"/f"{prior}.json").read_text())["day_status"],"complete")
    def test_retry_after_http_date_is_interpreted_in_utc(self):
        import datetime as dt
        now=dt.datetime(2026,12,29,20,0,tzinfo=dt.timezone.utc)
        self.assertEqual(retry_after_seconds({"Retry-After":"Tue, 29 Dec 2026 20:30:00 GMT"},now),1800)
    def test_systemd_exec_paths_match_documented_checkout_layout(self):
        project=Path(__file__).parents[1]
        expected="%h/.local/lib/cfi-aqm/gfo-analytics/cfi-air-quality-monitor/src/cfi_aqm.py"
        service=(project/"deploy/cfi-aqm-collect.service").read_text()
        daily=(project/"deploy/cfi-aqm-daily.service").read_text()
        guide=(project/"DEPLOYMENT-v0.1.md").read_text()
        self.assertIn(expected,service); self.assertIn(expected,daily)
        self.assertIn("~/.local/lib/cfi-aqm/gfo-analytics/cfi-air-quality-monitor",guide)
        self.assertIn("~/.local/lib/cfi-aqm/.venv/bin/python",guide)
    def test_migration_verifier_accepts_preserved_data_with_new_rows(self):
        source=self.root/"source"; target=self.root/"target"
        source.mkdir(); collect(source,source/"aqm.sqlite3",opener=Mock(return_value=Response(self.body)))
        target.mkdir(); shutil.copy2(source/"aqm.sqlite3",target/"aqm.sqlite3"); shutil.copytree(source/"raw",target/"raw")
        collect(target,target/"aqm.sqlite3",opener=Mock(return_value=Response(self.body)))
        result=compare_migrations(source,target)
        self.assertTrue(result["ok"]); self.assertEqual(result["raw"]["source_blobs_preserved"],1)
        self.assertEqual(result["tables"]["acquisition"]["target_rows"],2)
    def test_migration_verifier_detects_missing_database_rows_and_raw_blobs(self):
        source=self.root/"source"; target=self.root/"target"
        source.mkdir(); collect(source,source/"aqm.sqlite3",opener=Mock(return_value=Response(self.body)))
        target.mkdir(); shutil.copy2(source/"aqm.sqlite3",target/"aqm.sqlite3"); shutil.copytree(source/"raw",target/"raw")
        c=__import__("sqlite3").connect(target/"aqm.sqlite3"); c.execute("DELETE FROM acquisition"); c.commit(); c.close()
        next((target/"raw").rglob("*.json")).unlink()
        result=compare_migrations(source,target)
        self.assertFalse(result["ok"]); self.assertGreater(result["tables"]["acquisition"]["missing_or_changed"],0)
        self.assertEqual(result["raw"]["missing_or_changed"],1)
    def test_sessionless_verifier_script_has_valid_bash_syntax(self):
        script=Path(__file__).parents[1]/"deploy"/"verify_sessionless.sh"
        subprocess.run(["bash","-n",str(script)],check=True)
    def test_dst_ambiguous_and_nonexistent_times_do_not_get_fake_utc(self):
        self.assertEqual(classify_local_time("25-10-2026 02:30:00")["status"],"ambiguous_local_time")
        self.assertEqual(classify_local_time("29-03-2026 02:30:00")["status"],"nonexistent_local_time")
        self.assertEqual(classify_local_time("29-12-2026 20:59:00")["status"],"unambiguous_local_time")
    def test_raw_write_error_is_recorded(self):
        from unittest.mock import patch
        with patch("src.cfi_aqm.atomic_bytes",side_effect=OSError("disk full")):
            result=collect(self.root,self.root/"db.sqlite",opener=Mock(return_value=Response(self.body)))
        self.assertEqual(result["validation"],"storage_error")
        self.assertIn("disk full",result["error"])
        import sqlite3
        c=sqlite3.connect(self.root/"db.sqlite"); self.assertEqual(c.execute("select count(*) from acquisition").fetchone()[0],1); c.close()
    def test_status_warns_for_old_source_measurement(self):
        collect(self.root,self.root/"db.sqlite",opener=Mock(return_value=Response(self.body)))
        result=status(self.root/"db.sqlite",self.root)
        self.assertTrue(any(x.startswith("stale_current_measurement_over_15_minutes:") for x in result["warnings"]))

if __name__=="__main__": unittest.main()
