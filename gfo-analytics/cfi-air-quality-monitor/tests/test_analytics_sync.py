import importlib.util
import glob
import json
import os
import stat
import threading
import time
from unittest import mock
import sqlite3
import tempfile
import time
import unittest
from pathlib import Path


SCRIPT = Path(__file__).parents[1] / "deploy" / "sync_analytics.py"
spec = importlib.util.spec_from_file_location("sync_analytics", SCRIPT)
syncmod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(syncmod)
PREFLIGHT_SCRIPT = SCRIPT.with_name("preflight_readonly.py")
preflight_spec = importlib.util.spec_from_file_location("preflight_readonly", PREFLIGHT_SCRIPT)
preflight = importlib.util.module_from_spec(preflight_spec)
preflight_spec.loader.exec_module(preflight)
SNAPSHOT_SCRIPT = SCRIPT.with_name("snapshot_source.py")
snapshot_spec = importlib.util.spec_from_file_location("snapshot_source", SNAPSHOT_SCRIPT)
snapshotmod = importlib.util.module_from_spec(snapshot_spec)
snapshot_spec.loader.exec_module(snapshotmod)
PROFILE_SCRIPT = SCRIPT.with_name("grafana_bind_profile.py")
profile_spec = importlib.util.spec_from_file_location("grafana_bind_profile", PROFILE_SCRIPT)
bind_profile = importlib.util.module_from_spec(profile_spec)
profile_spec.loader.exec_module(bind_profile)
RECOVERY_SCRIPT = SCRIPT.with_name("grafana_config_recovery.py")
recovery_spec = importlib.util.spec_from_file_location("grafana_config_recovery", RECOVERY_SCRIPT)
config_recovery = importlib.util.module_from_spec(recovery_spec)
recovery_spec.loader.exec_module(config_recovery)


class AnalyticsSyncTests(unittest.TestCase):
    def test_measurement_contract_register_is_complete_and_conservative(self):
        rows = syncmod.load_measurement_contract()
        self.assertEqual(len(rows), 3 * 14)
        self.assertEqual({row[0] for row in rows}, {'bl-borik', 'bl-centar', 'bl-paprikovac'})
        self.assertEqual({row[5] for row in rows}, {'UNCONFIRMED'})
        self.assertTrue(all(row[3] is None and row[4] is None for row in rows))
        with tempfile.TemporaryDirectory() as tmp:
            invalid = Path(tmp) / 'contract.csv'
            invalid.write_text('station_id,station_label,source_field,measurement_unit,averaging_period,confirmation_status,supporting_source_reference,verification_date,notes\nbl-borik,Borik,PM2.5,,,CONFIRMED,reference,2026-12-30,missing semantics\n')
            with self.assertRaisesRegex(ValueError, 'requires both a unit and averaging period'):
                syncmod.load_measurement_contract(invalid)

    def test_dashboard_queries_execute_for_station_filters_ranges_and_gap_breaks(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); source = root / "source.sqlite3"; target = root / "analytics.sqlite3"
            c = sqlite3.connect(source)
            c.executescript("""
            CREATE TABLE acquisition(acquisition_id TEXT,source_id TEXT,requested_at_utc TEXT,completed_at_utc TEXT,http_status INTEGER,content_type TEXT,byte_count INTEGER,sha256 TEXT,raw_path TEXT,collector_version TEXT,validation_status TEXT,error TEXT);
            CREATE TABLE sample_revision(sample_id INTEGER,station_id TEXT,period TEXT,source_time_raw TEXT,payload_digest TEXT,parser_version TEXT,first_seen_utc TEXT);
            CREATE TABLE observation(sample_id INTEGER,field TEXT,raw_value TEXT,numeric_value REAL,unit TEXT);
            CREATE TABLE sample_acquisition(sample_id INTEGER,acquisition_id TEXT);
            """)
            stations = ('bl-borik', 'bl-centar', 'bl-paprikovac')
            fields = ('PM2.5','PM10','NO2','SO2','CO','O3','NO','soot','temp','humidity','pressure','wind_speed','wind_direction','noise')
            # 3 stations, two observations each; the second Centar point is a significant gap.
            base = 1798624800
            sample_id = 0
            for si, station in enumerate(stations):
                for point, stamp in enumerate((base, base + (1800 if station == 'bl-centar' else 300))):
                    sample_id += 1
                    local = __import__('datetime').datetime.fromtimestamp(stamp, __import__('datetime').timezone.utc).astimezone(__import__('zoneinfo').ZoneInfo('Europe/Sarajevo')).strftime('%d-%m-%Y %H:%M:%S')
                    acq = f'a{sample_id}'
                    c.execute("INSERT INTO acquisition VALUES(?,?,?,?,?,?,?,?,?,?,?,?)", (acq, station, '2026-12-30T10:00:00Z', '2026-12-30T10:00:05Z', 200, 'application/json', 20, f'h{sample_id}', 'private/raw.json', 'test', 'valid', None))
                    c.execute("INSERT INTO sample_revision VALUES(?,?,?,?,?,?,?)", (sample_id, station, 'current', local, f'd{sample_id}', 'test', '2026-12-30T10:00:05Z'))
                    c.execute("INSERT INTO sample_acquisition VALUES(?,?)", (sample_id, acq))
                    # Repeat an acquisition link for the first observation to prove charts do not multiply points.
                    if point == 0:
                        c.execute("INSERT INTO acquisition VALUES(?,?,?,?,?,?,?,?,?,?,?,?)", (acq+'-repeat', station, '2026-12-30T10:05:00Z', '2026-12-30T10:05:05Z', 200, 'application/json', 20, f'r{sample_id}', 'private/raw2.json', 'test', 'valid', None))
                        c.execute("INSERT INTO sample_acquisition VALUES(?,?)", (sample_id, acq+'-repeat'))
                    for fi, field in enumerate(fields):
                        value = float(si*100 + point*10 + fi + 1)
                        c.execute("INSERT INTO observation VALUES(?,?,?,?,?)", (sample_id, field, str(value), value, None))
            c.commit(); c.close()
            syncmod.sync(source, target, root)
            conn = sqlite3.connect(target)
            dashboards = sorted((SCRIPT.parents[1] / 'grafana' / 'dashboards').glob('*.json'))
            query_count = 0
            for dashboard_path in dashboards:
                dashboard = json.loads(dashboard_path.read_text())
                for panel in dashboard['panels']:
                    for query in panel.get('targets', []):
                        query_count += 1
                        self.assertNotIn('rawSql', query)
                        self.assertEqual(query['queryType'], 'time series' if panel['type']=='timeseries' else 'table')
                        self.assertEqual(query['rawQueryText'], query['queryText'])
                        self.assertEqual(query['datasource'], {'type': 'frser-sqlite-datasource', 'uid': 'cfi-aqm-sqlite'})
                        if panel['type'] == 'timeseries':
                            self.assertNotIn('source_time_raw', query['queryText'])
                            self.assertNotIn('first_seen_utc', query['queryText'])
                        sql = query['queryText'].replace('${__from}', str(base*1000)).replace('${__to}', str((base+4000)*1000))
                        for selection in (('bl-borik',), ('bl-borik', 'bl-centar'), stations):
                            quoted = ','.join("'" + item.replace("'", "''") + "'" for item in selection)
                            expanded = sql.replace('${station:sqlstring}', quoted)
                            rows = conn.execute(expanded).fetchall()
                            self.assertIsInstance(rows, list)
                            if panel['type'] == 'timeseries':
                                self.assertEqual(query['timeColumns'], ['time'])
                                self.assertTrue(all(isinstance(row[0], (int, type(None))) for row in rows))
                                self.assertTrue(all(row[0] is None or base <= row[0] <= base+4000 for row in rows))
                            else:
                                self.assertEqual(query['timeColumns'], [])
            conn.close()
            self.assertEqual(query_count, 32)
            # Overview trends keep a stable station metric, never timestamp labels; repeated acquisition links are irrelevant.
            overview = json.loads((SCRIPT.parents[1] / 'grafana/dashboards/air-quality-overview.json').read_text())
            pm = next(p for p in overview['panels'] if p['title'].startswith('PM2.5'))
            sql = pm['targets'][0]['queryText'].replace('${__from}', str(base*1000)).replace('${__to}', str((base+4000)*1000)).replace('${station:sqlstring}', "'bl-borik','bl-centar','bl-paprikovac'")
            c = sqlite3.connect(target); rows = c.execute(sql).fetchall(); c.close()
            self.assertEqual(len([r for r in rows if r[2] is not None]), 6)
            self.assertEqual({r[1] for r in rows if r[2] is not None}, {'Borik','Centar','Paprikovac'})
            self.assertTrue(any(r[2] is None for r in rows), 'significant observation gap must get a null break marker')
            narrow = sql.replace(str((base+4000)*1000), str((base+100)*1000))
            c = sqlite3.connect(target); narrow_rows = c.execute(narrow).fetchall(); c.close()
            self.assertLess(len(narrow_rows), len(rows), 'selected time range must filter trend history')
            for dashboard_path in dashboards:
                raw = dashboard_path.read_text().lower()
                self.assertNotIn('alerting', raw)

    def test_datasource_is_readonly_and_analytics_atomic_replacement_refreshes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); target = root / 'analytics.sqlite3'
            c = sqlite3.connect(target); c.execute('CREATE TABLE monitor_status(key TEXT,value TEXT)'); c.execute("INSERT INTO monitor_status VALUES('sync','one')"); c.commit(); c.close()
            # A separate read-only connection cannot mutate the published analytics DB.
            c = sqlite3.connect(f'file:{target}?mode=ro&_pragma=query_only(1)', uri=True)
            self.assertEqual(c.execute("SELECT value FROM monitor_status WHERE key='sync'").fetchone()[0], 'one')
            with self.assertRaises(sqlite3.OperationalError):
                c.execute("UPDATE monitor_status SET value='mutated'")
            c.close()
            replacement = root / 'replacement.sqlite3'
            c = sqlite3.connect(replacement); c.execute('CREATE TABLE monitor_status(key TEXT,value TEXT)'); c.execute("INSERT INTO monitor_status VALUES('sync','two')"); c.commit(); c.close()
            os.replace(replacement, target)
            c = sqlite3.connect(f'file:{target}?mode=ro&_pragma=query_only(1)', uri=True)
            self.assertEqual(c.execute("SELECT value FROM monitor_status WHERE key='sync'").fetchone()[0], 'two')
            c.close()

    def test_grafana_profiles_allow_only_local_explicit_ipv4(self):
        self.assertEqual(bind_profile.resolve_bind_address('LOOPBACK'), '127.0.0.1')
        with self.assertRaises(ValueError):
            bind_profile.resolve_bind_address('LOOPBACK', '192.0.2.5')
        with self.assertRaises(ValueError):
            bind_profile.resolve_bind_address('LAN')
        with self.assertRaises(ValueError):
            bind_profile.resolve_bind_address('LAN', '0.0.0.0', {'192.168.1.8'})
        with self.assertRaises(ValueError):
            bind_profile.resolve_bind_address('LAN', '192.168.1.9', {'192.168.1.8'})
        self.assertEqual(bind_profile.resolve_bind_address('LAN', '192.168.1.8', {'192.168.1.8'}), '192.168.1.8')

    def test_fix03_upgrade_is_repeatable_and_has_separate_config_recovery(self):
        deploy = SCRIPT.with_name('grafana-admin-fix03-deploy.sh').read_text()
        rollback = SCRIPT.with_name('grafana-admin-fix03-rollback.sh').read_text()
        self.assertIn('if [[ ! -e "$STATE_DIR/backup-complete" ]]', deploy)
        self.assertIn('backup_item "$INI" grafana-ini', deploy)
        self.assertIn('trap \'rc=$?; if [[ $rc -ne 0 ]]; then rollback; fi\' EXIT', deploy)
        self.assertIn('restore_item /etc/grafana/grafana.ini grafana-ini', rollback)
        self.assertIn('restore_item /etc/grafana/provisioned-dashboards/cfi-aqm dashboards', rollback)
        self.assertNotIn('cfi-aqm-collect', deploy + rollback)
        self.assertNotIn('/home/cfi-aqm/.local/share/cfi-aqm', deploy + rollback)
        self.assertNotIn('iptables', deploy + rollback)
        self.assertIn('mode=ro&_pragma=query_only(1)', (SCRIPT.parents[1] / 'grafana/provisioning/datasources/cfi-aqm.yaml').read_text())

    def test_viz002_admin_deploy_and_rollback_are_scoped_to_analytics_and_grafana(self):
        deploy = SCRIPT.with_name('grafana-admin-viz002-deploy.sh').read_text()
        rollback = SCRIPT.with_name('grafana-admin-viz002-rollback.sh').read_text()
        self.assertIn('/var/lib/cfi-aqm-grafana-viz002', deploy + rollback)
        self.assertIn('measurement-contract-v0.2.csv', deploy + rollback)
        self.assertIn('sync_analytics.py', deploy + rollback)
        self.assertIn('start cfi-aqm-analytics-pipeline.service', deploy + rollback)
        for content in (deploy, rollback):
            self.assertNotIn('cfi-aqm-collect', content)
            self.assertNotIn('cfi-aqm-daily', content)
            self.assertNotIn('staging/collector-snapshot.sqlite3', content)
            self.assertNotIn('raw/', content)
            self.assertNotIn('iptables', content)
        installer = SCRIPT.with_name('grafana-admin-install.sh').read_text()
        self.assertIn('measurement-contract-v0.2.csv', installer)

    def test_fix03_config_backup_restore_and_absent_path_recovery(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); state = root / 'private-state'; config = root / 'grafana.ini'
            config.write_text('[server]\nhttp_addr = 127.0.0.1\n')
            config_recovery.backup(config, state, 'ini')
            config.write_text('[server]\nhttp_addr = 192.168.1.8\n')
            config_recovery.restore(config, state, 'ini')
            self.assertIn('127.0.0.1', config.read_text())
            absent = root / 'provisioning' / 'dashboards.yml'
            config_recovery.backup(absent, state, 'dashboards')
            absent.parent.mkdir(parents=True)
            absent.write_text('mutated')
            config_recovery.restore(absent, state, 'dashboards')
            self.assertFalse(absent.exists())
            config_recovery.restore(absent, state, 'dashboards')
            original_dir = root / 'dashboard-dir'
            original_dir.mkdir(); (original_dir / 'one.json').write_text('{"version":1}')
            config_recovery.backup(original_dir, state, 'dashboard-dir')
            (original_dir / 'one.json').write_text('{"version":2}')
            (original_dir / 'extra.json').write_text('{}')
            config_recovery.restore(original_dir, state, 'dashboard-dir')
            self.assertEqual((original_dir / 'one.json').read_text(), '{"version":1}')
            self.assertFalse((original_dir / 'extra.json').exists())

    def test_install_hardening_is_pinned_dynamic_and_precedes_package_start(self):
        installer = SCRIPT.with_name("grafana-admin-install.sh").read_text()
        self.assertNotIn("/run/user/1001", installer)
        self.assertIn('SERVICE_UID="$(id -u "$SERVICE_USER")"', installer)
        self.assertIn("PLUGIN_VERSION=4.1.3", installer)
        self.assertNotIn("grafana-cli", installer)
        self.assertIn('cli --homepath "$GRAFANA_HOME" --config "$GRAFANA_CONFIG"', installer)
        self.assertLess(installer.index('Environment=\"GF_SERVER_HTTP_ADDR=$BIND_ADDRESS\"'), installer.index('apt-get install -y grafana'))
        self.assertIn("assert_grafana_profile_only", installer)
        self.assertIn("preinstall_disabled", installer)
        self.assertIn("grafana_bind_profile.py", installer)
        rollback = SCRIPT.with_name("grafana-admin-rollback.sh").read_text()
        self.assertNotIn("grafana-cli", rollback)
        self.assertIn('cli --homepath "$GRAFANA_HOME" --config "$GRAFANA_CONFIG"', rollback)
        self.assertIn('SERVICE_UID="$(id -u "$SERVICE_USER")"', rollback)
        self.assertNotIn("cfi-aqm-collect.service", rollback)
        self.assertNotIn("/home/cfi-aqm/.local/share/cfi-aqm", rollback)
        lock = SCRIPT.parents[1] / "grafana" / "plugins.lock"
        self.assertIn("version=4.1.3", lock.read_text())
        sync_unit = SCRIPT.with_name("cfi-aqm-analytics-sync.service").read_text()
        self.assertIn("/var/lib/cfi-aqm-staging/collector-snapshot.sqlite3", sync_unit)
        self.assertIn("ReadOnlyPaths=%h/.local/share/cfi-aqm /var/lib/cfi-aqm-staging", sync_unit)
        snapshot_unit = SCRIPT.with_name("cfi-aqm-snapshot.service").read_text()
        self.assertIn("ReadWritePaths=%h/.local/share/cfi-aqm /var/lib/cfi-aqm-staging", snapshot_unit)
        self.assertIn('mode=ro', SNAPSHOT_SCRIPT.read_text())
        pipeline = SCRIPT.with_name("cfi-aqm-analytics-pipeline.service").read_text()
        self.assertLess(pipeline.index("start cfi-aqm-snapshot.service"), pipeline.index("start cfi-aqm-analytics-sync.service"))
        timer = SCRIPT.with_name("cfi-aqm-analytics-sync.timer").read_text()
        self.assertIn("Unit=cfi-aqm-analytics-pipeline.service", timer)
        install_service = SCRIPT.with_name("grafana-admin-install.sh").read_text()
        self.assertIn("-m 0700 \"$STAGING_DIR\"", install_service)
        narrow = SCRIPT.with_name("grafana-admin-fix02-deploy.sh").read_text()
        self.assertNotIn("grafana-server", narrow)
        self.assertNotIn("apt-get", narrow)
        self.assertNotIn("cfi-aqm-collect", narrow)
        self.assertIn("restart cfi-aqm-analytics-sync.timer", narrow)

    def test_recent_raw_blob_during_collector_db_commit_gap_is_pending_then_flagged(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); data = root / "data"; data.mkdir()
            source, target = data / "aqm.sqlite3", root / "analytics.db"
            c = sqlite3.connect(source); c.executescript("""
            CREATE TABLE acquisition(acquisition_id TEXT,source_id TEXT,requested_at_utc TEXT,completed_at_utc TEXT,http_status INTEGER,content_type TEXT,byte_count INTEGER,sha256 TEXT,raw_path TEXT,collector_version TEXT,validation_status TEXT,error TEXT);
            CREATE TABLE sample_revision(sample_id INTEGER,station_id TEXT,period TEXT,source_time_raw TEXT,payload_digest TEXT,parser_version TEXT,first_seen_utc TEXT);
            CREATE TABLE observation(sample_id INTEGER,field TEXT,raw_value TEXT,numeric_value REAL,unit TEXT);
            CREATE TABLE sample_acquisition(sample_id INTEGER,acquisition_id TEXT);
            """); c.commit(); c.close()
            raw = b'{"fresh":"atomic raw file"}'
            import hashlib
            digest = hashlib.sha256(raw).hexdigest()
            path = data / "raw" / digest[:2] / (digest + ".json")
            path.parent.mkdir(parents=True); path.write_bytes(raw)
            result = syncmod.sync(source, target, data)
            c = sqlite3.connect(target)
            status = dict(c.execute("SELECT key,value FROM monitor_status")); c.close()
            self.assertEqual(status["raw_integrity_errors"], "0")
            self.assertEqual(status["raw_pending_unreferenced"], "1")
            os.utime(path, (time.time() - 700, time.time() - 700))
            syncmod.sync(source, target, data)
            c = sqlite3.connect(target); status = dict(c.execute("SELECT key,value FROM monitor_status")); c.close()
            self.assertEqual(status["raw_integrity_errors"], "1")
            self.assertEqual(status["raw_pending_unreferenced"], "0")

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
            staging = root / "staging.sqlite3"
            snapshotmod.snapshot(source, staging)
            result = syncmod.sync(staging, target)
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
            unchanged = sqlite3.connect(source)
            self.assertEqual(unchanged.execute("SELECT count(*) FROM event").fetchone()[0], 1)
            unchanged.close()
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

    def test_readonly_preflight_checks_archive_without_mutating_database(self):
        with tempfile.TemporaryDirectory() as tmp:
            data = Path(tmp)
            raw = b'{"ok":true}'
            import hashlib
            digest = hashlib.sha256(raw).hexdigest()
            path = data / "raw" / digest[:2] / (digest + ".json")
            path.parent.mkdir(parents=True)
            path.write_bytes(raw)
            source = data / "aqm.sqlite3"
            c = sqlite3.connect(source)
            c.executescript("""
            CREATE TABLE acquisition(acquisition_id TEXT,validation_status TEXT,completed_at_utc TEXT,sha256 TEXT,raw_path TEXT);
            CREATE TABLE sample_revision(station_id TEXT);
            """)
            c.execute("INSERT INTO acquisition VALUES(?,?,?,?,?)", ("a", "valid", "2026-12-29T10:00:00Z", digest, str(path.relative_to(data))))
            c.execute("INSERT INTO sample_revision VALUES('bl-borik')")
            c.commit(); c.close()
            before = source.stat().st_mtime_ns
            result = preflight.inspect(data)
            self.assertTrue(result["ok"])
            self.assertEqual(result["raw_files_checked"], 1)
            self.assertEqual(source.stat().st_mtime_ns, before)


class SourceSnapshotTests(unittest.TestCase):
    def create_wal_db(self, path):
        c = sqlite3.connect(path)
        self.assertEqual(c.execute("PRAGMA journal_mode=WAL").fetchone()[0].lower(), "wal")
        c.execute("CREATE TABLE reading(value INTEGER)")
        c.execute("INSERT INTO reading VALUES(42)")
        c.commit(); c.close()
        self.assertFalse(Path(str(path) + "-wal").exists())
        self.assertFalse(Path(str(path) + "-shm").exists())

    def test_reproduce_ro_wal_backup_failure_when_directory_is_sandbox_readonly(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); source_dir = root / "source"; stage_dir = root / "stage"
            source_dir.mkdir(); stage_dir.mkdir()
            source = source_dir / "live.sqlite3"
            self.create_wal_db(source)
            os.chmod(source_dir, 0o500)
            try:
                with self.assertRaises(sqlite3.OperationalError):
                    snapshotmod.snapshot(source, stage_dir / "published.sqlite3")
                self.assertFalse((stage_dir / "published.sqlite3").exists())
            finally:
                os.chmod(source_dir, 0o700)

    def test_absent_wal_shm_snapshot_is_independent_and_does_not_change_source_mode(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); source = root / "live.sqlite3"; target = root / "stage" / "snapshot.sqlite3"
            self.create_wal_db(source)
            result = snapshotmod.snapshot(source, target)
            self.assertTrue(result["ok"])
            self.assertEqual(result["journal_mode"], "delete")
            self.assertFalse(Path(str(target) + "-wal").exists())
            self.assertFalse(Path(str(target) + "-shm").exists())
            self.assertEqual(stat.S_IMODE(target.stat().st_mode), 0o600)
            c = sqlite3.connect(f"file:{target}?mode=ro", uri=True)
            self.assertEqual(c.execute("PRAGMA integrity_check").fetchone()[0], "ok")
            self.assertEqual(c.execute("PRAGMA journal_mode").fetchone()[0].lower(), "delete")
            self.assertEqual(c.execute("SELECT value FROM reading").fetchall(), [(42,)])
            c.close()
            c = sqlite3.connect(source)
            self.assertEqual(c.execute("PRAGMA journal_mode").fetchone()[0].lower(), "wal")
            c.close()

    def test_snapshot_succeeds_during_concurrent_wal_transactions(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); source = root / "live.sqlite3"; target = root / "stage.sqlite3"
            c = sqlite3.connect(source)
            c.execute("PRAGMA journal_mode=WAL")
            c.execute("CREATE TABLE batch(batch_id INTEGER, item INTEGER, padding BLOB)")
            c.execute("CREATE TABLE marker(batch_id INTEGER PRIMARY KEY)")
            c.execute("CREATE TABLE seed(value BLOB)")
            c.executemany("INSERT INTO seed VALUES(?)", [(b'z'*4096,) for _ in range(5000)])
            c.commit(); c.close()
            ready = threading.Event(); committed = threading.Event(); errors = []
            def writer():
                try:
                    db = sqlite3.connect(source, timeout=10)
                    ready.set()
                    for batch in range(40):
                        with db:
                            db.execute("INSERT INTO marker VALUES(?)", (batch,))
                            db.executemany("INSERT INTO batch VALUES(?,?,?)", [(batch, i, b'x'*4096) for i in range(50)])
                        committed.set()
                    db.close()
                except Exception as exc:
                    errors.append(exc); ready.set()
            thread = threading.Thread(target=writer)
            thread.start(); self.assertTrue(ready.wait(5))
            overlap = []
            def during_backup(status, remaining, total):
                if not overlap:
                    overlap.append(True)
                    self.assertTrue(committed.wait(5), "writer did not commit while the backup was in progress")
            result = snapshotmod.snapshot(source, target, progress=during_backup)
            thread.join(20)
            self.assertFalse(thread.is_alive())
            self.assertEqual(errors, [])
            self.assertTrue(result["ok"])
            c = sqlite3.connect(f"file:{target}?mode=ro", uri=True)
            markers = c.execute("SELECT count(*) FROM marker").fetchone()[0]
            items = c.execute("SELECT count(*) FROM batch").fetchone()[0]
            self.assertEqual(items, markers * 50)
            self.assertEqual(c.execute("PRAGMA integrity_check").fetchone()[0], "ok")
            c.close()

    def test_failed_atomic_publish_keeps_previous_snapshot(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); source = root / "live.sqlite3"; target = root / "snapshot.sqlite3"
            self.create_wal_db(source)
            snapshotmod.snapshot(source, target)
            previous = target.read_bytes()
            c = sqlite3.connect(source)
            c.execute("INSERT INTO reading VALUES(99)"); c.commit(); c.close()
            with mock.patch.object(snapshotmod.os, "replace", side_effect=OSError("simulated publish interruption")):
                with self.assertRaises(OSError):
                    snapshotmod.snapshot(source, target)
            self.assertEqual(target.read_bytes(), previous)
            self.assertEqual(list(root.glob(".snapshot.sqlite3.*.staging")), [])
            c = sqlite3.connect(f"file:{target}?mode=ro", uri=True)
            self.assertEqual(c.execute("PRAGMA integrity_check").fetchone()[0], "ok")
            self.assertEqual(c.execute("SELECT value FROM reading").fetchall(), [(42,)])
            c.close()


if __name__ == "__main__":
    unittest.main()
