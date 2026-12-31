import importlib.util
import glob
import json
import os
import stat
import subprocess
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
RUNNER_SCRIPT = SCRIPT.with_name("run_analytics_pipeline.py")
runner_spec = importlib.util.spec_from_file_location("run_analytics_pipeline", RUNNER_SCRIPT)
runner_module = importlib.util.module_from_spec(runner_spec)
runner_spec.loader.exec_module(runner_module)
LOCK_SCRIPT = SCRIPT.with_name("secure_pipeline_lock.py")
lock_spec = importlib.util.spec_from_file_location("secure_pipeline_lock", LOCK_SCRIPT)
lock_module = importlib.util.module_from_spec(lock_spec)
lock_spec.loader.exec_module(lock_module)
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
    def test_pipeline_runner_holds_lock_and_runs_snapshot_before_transform(self):
        with tempfile.TemporaryDirectory() as tmp:
            calls=[]
            lock_path=Path(tmp)/'pipeline.lock'; lock_path.touch()
            fd=os.open(lock_path,os.O_RDWR)
            with mock.patch.object(runner_module,'open_lock',return_value=fd):
                runner_module.run(lock_path,command_runner=lambda argv,check: calls.append((argv,check)))
            self.assertEqual([c[0][-1] for c in calls],['cfi-aqm-snapshot.service','cfi-aqm-analytics-sync.service'])
            self.assertTrue(all(c[1] is True for c in calls))
            with self.assertRaises(OSError): os.fstat(fd)
        unit=SCRIPT.with_name('cfi-aqm-analytics-pipeline.service').read_text()
        self.assertIn('/usr/local/lib/cfi-aqm/run_analytics_pipeline.py',unit)

    def test_secure_pipeline_lock_refuses_symlinks_and_does_not_truncate(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp); lockdir=root/'control'; lockdir.mkdir(mode=0o750); lock=os.getgid()
            os.chown(lockdir,os.getuid(),lock); os.chmod(lockdir,0o750)
            path=lockdir/'pipeline.lock'; path.write_bytes(b'keep-this-bytes'); os.chown(path,os.getuid(),lock); os.chmod(path,0o440)
            account=mock.Mock(pw_gid=lock)
            with mock.patch.object(lock_module.pwd,'getpwnam',return_value=account):
                lock_module.initialize(path,'test-user',os.getuid())
                fd=lock_module.open_lock(path,'test-user',os.getuid())
                self.assertEqual(path.read_bytes(),b'keep-this-bytes')
                with self.assertRaises(PermissionError): os.open(path,os.O_WRONLY|os.O_TRUNC)
                self.assertEqual((os.fstat(fd).st_dev,os.fstat(fd).st_ino),(path.stat().st_dev,path.stat().st_ino))
                os.close(fd)
                path.unlink(); target=root/'target'; target.write_bytes(b'untouched'); path.symlink_to(target)
                with self.assertRaises(OSError): lock_module.open_lock(path,'test-user',os.getuid())
                self.assertEqual(target.read_bytes(),b'untouched')

    def test_secure_pipeline_lock_detects_inode_replacement_during_open(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp); lockdir=root/'control'; lockdir.mkdir(mode=0o750)
            os.chown(lockdir,os.getuid(),os.getgid()); os.chmod(lockdir,0o750)
            path=lockdir/'pipeline.lock'; path.write_bytes(b'old'); os.chown(path,os.getuid(),os.getgid()); os.chmod(path,0o440)
            original_open=lock_module.os.open; swapped={'done':False}
            with mock.patch.object(lock_module.pwd,'getpwnam',return_value=mock.Mock(pw_gid=os.getgid())):
                lock_module.initialize(path,'test-user',os.getuid())
            def racing_open(candidate,flags,*args):
                fd=original_open(candidate,flags,*args)
                if candidate==path and not swapped['done']:
                    replacement=root/'replacement'; replacement.write_bytes(b'new')
                    os.chown(replacement,os.getuid(),os.getgid()); os.chmod(replacement,0o440)
                    os.replace(replacement,path); swapped['done']=True
                return fd
            with mock.patch.object(lock_module.pwd,'getpwnam',return_value=mock.Mock(pw_gid=os.getgid())), mock.patch.object(lock_module.os,'open',side_effect=racing_open):
                with self.assertRaisesRegex(RuntimeError,'path changed'):
                    lock_module.open_lock(path,'test-user',os.getuid())

    def test_lock_initializer_writes_host_identity_attestation_and_rejects_replacement(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp); lockdir=root/'control'; lockdir.mkdir(mode=0o750)
            os.chown(lockdir,os.getuid(),os.getgid()); os.chmod(lockdir,0o750)
            path=lockdir/'pipeline.lock'
            account=mock.Mock(pw_gid=os.getgid())
            with mock.patch.object(lock_module.pwd,'getpwnam',return_value=account):
                lock_module.initialize(path,'test-user',os.getuid())
                attest=json.loads(lock_module.attestation_path(path).read_text())
                st=path.stat()
                self.assertEqual((attest['host_uid'],attest['host_gid']),(os.getuid(),os.getgid()))
                self.assertEqual((attest['lock_dev'],attest['lock_ino'],attest['lock_ctime_ns']),
                                 (st.st_dev,st.st_ino,st.st_ctime_ns))
                self.assertEqual((path.stat().st_uid,path.stat().st_gid,stat.S_IMODE(path.stat().st_mode),path.stat().st_nlink),
                                 (os.getuid(),os.getgid(),0o440,1))
                fd=lock_module.open_lock(path,'test-user',os.getuid()); os.close(fd)
                replacement=root/'replacement'; replacement.write_bytes(b'')
                os.chown(replacement,os.getuid(),os.getgid()); os.chmod(replacement,0o440)
                os.replace(replacement,path)
                with self.assertRaisesRegex(RuntimeError,'attestation'):
                    lock_module.open_lock(path,'test-user',os.getuid())

    def test_lock_attestation_rejects_changed_metadata_and_extra_links(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp); lockdir=root/'control'; lockdir.mkdir(mode=0o750)
            os.chown(lockdir,os.getuid(),os.getgid()); os.chmod(lockdir,0o750)
            path=lockdir/'pipeline.lock'; account=mock.Mock(pw_gid=os.getgid())
            with mock.patch.object(lock_module.pwd,'getpwnam',return_value=account):
                lock_module.initialize(path,'test-user',os.getuid())
                os.chmod(path,0o400)
                with self.assertRaisesRegex(RuntimeError,'permissions'):
                    lock_module.open_lock(path,'test-user',os.getuid())
                os.chmod(path,0o440)
                os.link(path,root/'extra-link')
                with self.assertRaisesRegex(RuntimeError,'links'):
                    lock_module.open_lock(path,'test-user',os.getuid())
                (root/'extra-link').unlink()
                path.unlink()
                with self.assertRaises((FileNotFoundError,RuntimeError)):
                    lock_module.open_lock(path,'test-user',os.getuid())

    def test_lock_attestation_rejects_wrong_group_in_unprivileged_fixture(self):
        alternate=next((gid for gid in os.getgroups() if gid != os.getgid()),None)
        if alternate is None:
            self.skipTest('no alternate supplementary group available')
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp); lockdir=root/'control'; lockdir.mkdir(mode=0o750)
            os.chown(lockdir,os.getuid(),os.getgid()); os.chmod(lockdir,0o750)
            path=lockdir/'pipeline.lock'
            with mock.patch.object(lock_module.pwd,'getpwnam',return_value=mock.Mock(pw_gid=os.getgid())):
                lock_module.initialize(path,'test-user',os.getuid())
                os.chown(path,os.getuid(),alternate)
                with self.assertRaisesRegex(RuntimeError,'group'):
                    lock_module.open_lock(path,'test-user',os.getuid())

    def test_overflow_uid_is_not_accepted_without_matching_root_attestation(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp); lockdir=root/'control'; lockdir.mkdir(mode=0o750)
            os.chown(lockdir,os.getuid(),os.getgid()); os.chmod(lockdir,0o750)
            path=lockdir/'pipeline.lock'; path.touch(); os.chown(path,os.getuid(),os.getgid()); os.chmod(path,0o440)
            with mock.patch.object(lock_module.pwd,'getpwnam',return_value=mock.Mock(pw_gid=os.getgid())), \
                 mock.patch.object(lock_module,'_overflow_uid',return_value=os.getuid()):
                with self.assertRaises((FileNotFoundError,RuntimeError)):
                    lock_module.open_lock(path,'test-user',0)

    def test_lock_attestation_rejects_mismatched_ctime_binding(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp); lockdir=root/'control'; lockdir.mkdir(mode=0o750)
            os.chown(lockdir,os.getuid(),os.getgid()); os.chmod(lockdir,0o750)
            path=lockdir/'pipeline.lock'
            with mock.patch.object(lock_module.pwd,'getpwnam',return_value=mock.Mock(pw_gid=os.getgid())):
                lock_module.initialize(path,'test-user',os.getuid())
                att_path=lock_module.attestation_path(path)
                att=json.loads(att_path.read_text()); att['lock_ctime_ns']+=1
                os.chmod(att_path,0o600)
                att_path.write_text(json.dumps(att,sort_keys=True,separators=(',',':'))+'\n')
                os.chmod(att_path,0o440)
                with self.assertRaisesRegex(RuntimeError,'attestation'):
                    lock_module.open_lock(path,'test-user',os.getuid())

    def test_attestation_parent_gid_uses_namespace_map_and_overflow_gid(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp); gid_map=root/'gid_map'; overflow=root/'overflowgid'
            gid_map.write_text('1001 1001 1\n'); overflow.write_text('65534\n')
            # Production: /var/lib is host root:root, but its unmapped host GID 0
            # is observed as the namespace overflow GID under map 1001 -> 1001.
            self.assertEqual(lock_module._namespace_gid(0,gid_map,overflow),65534)
            self.assertTrue(lock_module._namespace_gid_matches(65534,0,gid_map,overflow))
            self.assertFalse(lock_module._namespace_gid_matches(1001,0,gid_map,overflow))
            self.assertEqual(lock_module._namespace_gid(1001,gid_map,overflow),1001)
            # A host namespace mapping preserves GID 0 directly.
            gid_map.write_text('0 0 4294967295\n')
            self.assertEqual(lock_module._namespace_gid(0,gid_map,overflow),0)

    def test_attestation_parent_rejects_changed_directory_identity(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp); lockdir=root/'control'; lockdir.mkdir(mode=0o750)
            os.chown(lockdir,os.getuid(),os.getgid()); os.chmod(lockdir,0o750)
            path=lockdir/'pipeline.lock'
            with mock.patch.object(lock_module.pwd,'getpwnam',return_value=mock.Mock(pw_gid=os.getgid())):
                lock_module.initialize(path,'test-user',os.getuid())
                att_path=lock_module.attestation_path(path)
                att=json.loads(att_path.read_text()); att['attestation_dir_ino']+=1
                os.chmod(att_path,0o600)
                att_path.write_text(json.dumps(att,sort_keys=True,separators=(',',':'))+'\n')
                os.chmod(att_path,0o440)
                with self.assertRaisesRegex(RuntimeError,'directory identity changed'):
                    lock_module.open_lock(path,'test-user',os.getuid())

    def test_initializer_cannot_attest_non_root_host_objects(self):
        if os.geteuid() == 0:
            self.skipTest('test requires an unprivileged test runner')
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp); lockdir=root/'control'; lockdir.mkdir(mode=0o750)
            os.chown(lockdir,os.getuid(),os.getgid()); os.chmod(lockdir,0o750)
            path=lockdir/'pipeline.lock'
            with mock.patch.object(lock_module.pwd,'getpwnam',return_value=mock.Mock(pw_gid=os.getgid())):
                with self.assertRaisesRegex(RuntimeError,'host root UID namespace'):
                    lock_module.initialize(path,'test-user',0)
            self.assertFalse(path.exists())

    def test_rollback_preserves_namespace_safe_lock_helper(self):
        project=SCRIPT.parents[1]
        phase=(project/'deploy/viz002_admin_phase.py').read_text()
        deploy=(project/'deploy/grafana-admin-viz002-deploy.sh').read_text()
        rollback=(project/'deploy/grafana-admin-viz002-rollback.sh').read_text()
        self.assertIn('namespace-safe lock helper',phase)
        self.assertIn('atomic_install(Path(__file__).resolve().parent / "secure_pipeline_lock.py"',phase)
        self.assertNotIn('(\"lock-helper\", LIB / \"secure_pipeline_lock.py\")',phase)
        self.assertIn('"$LOCK_HELPER" init',deploy)
        self.assertIn('lock-helper',rollback)  # retained recovery snapshot is integrity-checked

    def test_competing_pipeline_invocations_serialize_on_root_controlled_lock(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp); lockdir=root/'control'; lockdir.mkdir(mode=0o750)
            os.chown(lockdir,os.getuid(),os.getgid()); os.chmod(lockdir,0o750)
            path=lockdir/'pipeline.lock'; path.touch(); os.chown(path,os.getuid(),os.getgid()); os.chmod(path,0o440)
            with mock.patch.object(lock_module.pwd,'getpwnam',return_value=mock.Mock(pw_gid=os.getgid())):
                lock_module.initialize(path,'test-user',os.getuid())
            active={'count':0,'maximum':0}; guard=threading.Lock()
            def command(_argv,check):
                self.assertTrue(check)
                with guard:
                    active['count']+=1; active['maximum']=max(active['maximum'],active['count'])
                time.sleep(.02)
                with guard: active['count']-=1
            def run_pipeline():
                with mock.patch.object(lock_module.pwd,'getpwnam',return_value=mock.Mock(pw_gid=os.getgid())):
                    with mock.patch.object(runner_module,'open_lock',side_effect=lambda p:lock_module.open_lock(p,'test-user',os.getuid())):
                        runner_module.run(path,command_runner=command)
            threads=[threading.Thread(target=run_pipeline) for _ in range(2)]
            for thread in threads: thread.start()
            for thread in threads: thread.join(2)
            self.assertTrue(all(not thread.is_alive() for thread in threads))
            self.assertEqual(active['maximum'],1)

    def test_privileged_scripts_refuse_to_run_without_explicit_owner_authorization(self):
        project=SCRIPT.parents[1]
        deploy=project/'deploy/grafana-admin-viz002-deploy.sh'
        rollback=project/'deploy/grafana-admin-viz002-rollback.sh'
        for command in (["bash",str(deploy),str(project),"a"*40], ["bash",str(rollback),str(project),"a"*40,"viz002-aaaaaaaaaaaa-20261230T000000Z-1"]):
            result=subprocess.run(command,text=True,capture_output=True,check=False)
            self.assertNotEqual(result.returncode,0)
            self.assertIn('explicit owner approval',result.stderr)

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
            fields = ('PM2.5','PM10','NO2','SO2','CO','O3','NO','soot','temperature','humidity','pressure','wind_speed','wind_direction','noise')
            # 3 stations, two observations each; the second Centar point is a significant gap.
            base = 1798624800
            sample_id = 0
            for si, station in enumerate(stations):
                for point, stamp in enumerate((base, base + (1800 if station == 'bl-centar' else 300))):
                    sample_id += 1
                    local = __import__('datetime').datetime.fromtimestamp(stamp, __import__('datetime').timezone.utc).astimezone(__import__('zoneinfo').ZoneInfo('Europe/Sarajevo')).strftime('%d-%m-%Y %H:%M:%S')
                    acq = f'a{sample_id}'
                    c.execute("INSERT INTO acquisition VALUES(?,?,?,?,?,?,?,?,?,?,?,?)", (acq, station, '2026-12-30T10:00:00Z', '2026-12-30T10:00:05Z', 200, 'application/json', 20, f'h{sample_id}', 'private/raw.json', 'test', 'valid', None))
                    c.execute("INSERT INTO sample_revision VALUES(?,?,?,?,?,?,?)", (sample_id, station, 'current', local, f'd{sample_id}', 'test', __import__('datetime').datetime.fromtimestamp(stamp, __import__('datetime').timezone.utc).isoformat(timespec='seconds').replace('+00:00','Z')))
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
                            self.assertNotIn('source_time_raw', query['queryText'])
                            self.assertNotIn('source_time_utc', query['queryText'])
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
                                self.assertEqual([row[0] for row in rows], sorted(row[0] for row in rows))
                                self.assertTrue(rows, f"trend query returned no rows: {panel['title']}")
                                self.assertIn('ORDER BY time,metric', query['queryText'])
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

    def _make_source(self, path):
        c = sqlite3.connect(path)
        c.executescript("""
        CREATE TABLE acquisition(acquisition_id TEXT,source_id TEXT,requested_at_utc TEXT,completed_at_utc TEXT,http_status INTEGER,content_type TEXT,byte_count INTEGER,sha256 TEXT,raw_path TEXT,collector_version TEXT,validation_status TEXT,error TEXT);
        CREATE TABLE sample_revision(sample_id INTEGER,station_id TEXT,period TEXT,source_time_raw TEXT,payload_digest TEXT,parser_version TEXT,first_seen_utc TEXT);
        CREATE TABLE observation(sample_id INTEGER,field TEXT,raw_value TEXT,numeric_value REAL,unit TEXT);
        CREATE TABLE sample_acquisition(sample_id INTEGER,acquisition_id TEXT);
        """)
        return c

    def test_latest_observation_uses_source_wall_time_not_reacquisition_time(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp); source=root/'source.sqlite3'; target=root/'analytics.sqlite3'; c=self._make_source(source)
            records=[
                (1,'30-12-2026 10:00:00','2026-12-30T10:01:00Z',10.0,'a-old','2026-12-30T10:01:10Z'),
                (2,'30-12-2026 10:05:00','2026-12-30T10:06:00Z',20.0,'a-new','2026-12-30T10:06:10Z'),
                (3,'invalid','2026-12-30T10:08:00Z',99.0,'a-invalid','2026-12-30T10:08:10Z'),
            ]
            for sid,raw,first,value,aid,acquired in records:
                c.execute('INSERT INTO sample_revision VALUES(?,?,?,?,?,?,?)',(sid,'bl-borik','current',raw,f'd{sid}','test',first))
                c.execute('INSERT INTO observation VALUES(?,?,?,?,?)',(sid,'PM2.5',str(value),value,None))
                c.execute('INSERT INTO acquisition VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',(aid,'src',acquired,acquired,200,'application/json',10,f'h{sid}',None,'test','valid',None))
                c.execute('INSERT INTO sample_acquisition VALUES(?,?)',(sid,aid))
            # The old 10:00 source sample is acquired again at 10:07. This must not move it to latest.
            c.execute('INSERT INTO acquisition VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',('a-old-repeat','src','2026-12-30T10:07:00Z','2026-12-30T10:07:05Z',200,'application/json',10,'repeat',None,'test','valid',None))
            c.execute("INSERT INTO sample_acquisition VALUES(1,'a-old-repeat')")
            c.commit(); c.close(); syncmod.sync(source,target)
            dashboard=json.loads((SCRIPT.parents[1]/'grafana/dashboards/air-quality-overview.json').read_text())
            panel=next(p for p in dashboard['panels'] if p['title'].startswith('Latest by source wall-time'))
            sql=panel['targets'][0]['queryText'].replace('${station:sqlstring}',"'bl-borik'")
            c=sqlite3.connect(target); rows=c.execute(sql).fetchall(); c.close()
            pm=next(r for r in rows if r[2]=='PM2.5')
            self.assertEqual(pm[3],20.0)
            self.assertEqual(pm[-1],2)
            self.assertEqual(pm[4],'UNIT/PERIOD NOT CONFIRMED')
            self.assertIsNone(pm[11])
            self.assertIn('source timezone unconfirmed',pm[12])
            # A later sample revision at the same valid source wall time wins deterministically.
            c=sqlite3.connect(source)
            c.execute('INSERT INTO sample_revision VALUES(?,?,?,?,?,?,?)',(4,'bl-borik','current','30-12-2026 10:05:00','d4','test','2026-12-30T10:09:00Z'))
            c.execute('INSERT INTO observation VALUES(?,?,?,?,?)',(4,'PM2.5','21',21.0,None))
            c.execute('INSERT INTO acquisition VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',('a-revision','src','2026-12-30T10:09:01Z','2026-12-30T10:09:02Z',200,'application/json',10,'h4',None,'test','valid',None))
            c.execute("INSERT INTO sample_acquisition VALUES(4,'a-revision')"); c.commit(); c.close()
            syncmod.sync(source,target)
            c=sqlite3.connect(target); rows=c.execute(sql).fetchall(); c.close()
            pm=next(r for r in rows if r[2]=='PM2.5')
            self.assertEqual((pm[3],pm[-1]),(21.0,4))

    def test_diagnostic_and_repeat_queries_use_exact_utc_ranges_and_count_invalid_coverage(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp); source=root/'source.sqlite3'; target=root/'analytics.sqlite3'; c=self._make_source(source)
            samples=[(1,'30-12-2026 10:00:00','2026-12-30T10:00:00Z'),(2,'30-12-2026 10:05:00','2026-12-30T10:05:00Z'),(3,'not-a-time','2026-12-31T00:00:00Z')]
            for sid,raw,first in samples:
                c.execute('INSERT INTO sample_revision VALUES(?,?,?,?,?,?,?)',(sid,'bl-borik','current',raw,f'd{sid}','test',first))
                c.execute('INSERT INTO observation VALUES(?,?,?,?,?)',(sid,'NO2',str(sid),float(sid),None))
            acqs=[
              ('a0',1,'2026-12-30T09:58:59.999Z'),('a1',1,'2026-12-30T09:59:00Z'),
              ('a2',1,'2026-12-30T10:02:10.250+00:00'),('a3',2,'2026-12-30T10:07:59.900Z'),
              ('a4',2,'2026-12-30T10:08:00Z'),('a5',3,'2026-12-31T00:00:00Z')]
            for aid,sid,completed in acqs:
                c.execute('INSERT INTO acquisition VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',(aid,'src',completed,completed,200,'application/json',10,aid,None,'test','valid',None))
                c.execute('INSERT INTO sample_acquisition VALUES(?,?)',(sid,aid))
            c.commit(); c.close(); syncmod.sync(source,target)
            dashboard=json.loads((SCRIPT.parents[1]/'grafana/dashboards/data-integrity-monitoring.json').read_text())
            attempts=next(p for p in dashboard['panels'] if p['id']==3)['targets'][0]['queryText']
            diagnostics=next(p for p in dashboard['panels'] if p['id']==4)['targets'][0]['queryText']
            repeats=next(p for p in dashboard['panels'] if p['id']==5)['targets'][0]['queryText']
            coverage=next(p for p in dashboard['panels'] if p['id']==6)['targets'][0]['queryText']
            from datetime import datetime, timezone
            def epoch(text): return int(datetime.fromisoformat(text.replace('Z','+00:00')).timestamp()*1000)
            station="'bl-borik'"
            lo=epoch('2026-12-30T09:59:00Z'); hi=epoch('2026-12-30T10:08:00Z')
            c=sqlite3.connect(target)
            expand=lambda sql,a,b: sql.replace('${station:sqlstring}',station).replace('${__from}',str(a)).replace('${__to}',str(b))
            attempt_rows=c.execute(expand(attempts,lo,hi)).fetchall()
            self.assertEqual(len(attempt_rows),4)
            self.assertEqual({r[0] for r in attempt_rows},{'a1','a2','a3','a4'})
            diag=c.execute(expand(diagnostics,lo,hi)).fetchall()
            self.assertEqual(len(diag),4)
            self.assertEqual({r[-1] for r in diag},{'a1','a2','a3','a4'})
            repeated=c.execute(expand(repeats,lo,hi)).fetchall()
            self.assertEqual({(r[-1],r[4]) for r in repeated},{(1,2),(2,2)})
            midnight_lo=epoch('2026-12-30T10:07:59.5Z'); midnight_hi=epoch('2026-12-31T00:00:00Z')
            cross=c.execute(expand(diagnostics,midnight_lo,midnight_hi)).fetchall()
            self.assertEqual({r[-1] for r in cross},{'a3','a4','a5'})
            cov=c.execute(expand(coverage,lo,epoch('2026-12-31T00:00:01Z'))).fetchall()
            self.assertEqual(cov[0][2],3)
            self.assertEqual(cov[0][3],2)
            self.assertEqual(cov[0][4],1)
            self.assertEqual(cov[0][5],0)
            c.close()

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
        self.assertIn('run_analytics_pipeline.py', (SCRIPT.parents[1]/'deploy/cfi-aqm-analytics-pipeline.service').read_text())
        self.assertIn('open_lock(lock_path)', RUNNER_SCRIPT.read_text())
        self.assertIn('"$LOCK_HELPER" run --', deploy)
        self.assertIn('"$LOCK_HELPER" run --', rollback)
        self.assertIn('/var/lib/cfi-aqm-analytics-lock/pipeline.lock', (SCRIPT.parents[1]/'deploy/secure_pipeline_lock.py').read_text())
        self.assertIn('os.O_NOFOLLOW', (SCRIPT.parents[1]/'deploy/secure_pipeline_lock.py').read_text())
        self.assertIn('fstat(fd)', (SCRIPT.parents[1]/'deploy/secure_pipeline_lock.py').read_text())
        self.assertIn('sha256sum --check deploy/viz002-payload.sha256', deploy + rollback)
        self.assertIn('hostname -s', deploy + rollback)
        self.assertNotIn('|| true', deploy + rollback)
        self.assertIn('is-active --quiet cfi-aqm-analytics-sync.timer', deploy)
        self.assertIn('integrity_check', deploy)
        self.assertIn('measurement_contract', deploy)
        for content in (deploy, rollback):
            self.assertNotIn('cfi-aqm-collect', content)
            self.assertNotIn('cfi-aqm-daily', content)
            self.assertNotIn('staging/collector-snapshot.sqlite3', content)
            self.assertNotIn('raw/', content)
            self.assertNotIn('iptables', content)
        installer = SCRIPT.with_name('grafana-admin-install.sh').read_text()
        self.assertIn('measurement-contract-v0.2.csv', installer)
        self.assertIn('/var/lib/cfi-aqm-analytics-lock', installer)
        self.assertIn('--owner-approved-auto-recovery', deploy)
        self.assertIn('--owner-approved-rollback', rollback)
        self.assertIn('did not drain within 120 seconds', deploy)
        self.assertIn('run_locked_phase gate', deploy + rollback)
        self.assertIn('list-jobs --no-legend --no-pager', deploy + rollback)
        self.assertNotIn('mask --runtime', deploy + rollback)
        self.assertNotIn(' unmask ', deploy + rollback)
        self.assertLess(deploy.index('stop cfi-aqm-analytics-sync.timer'), deploy.index('run_locked_phase gate'))
        self.assertLess(deploy.index('run_locked_phase gate'), deploy.index('run_locked_phase install'))
        self.assertLess(rollback.index('stop cfi-aqm-analytics-sync.timer'), rollback.index('run_locked_phase gate'))
        self.assertLess(rollback.index('run_locked_phase gate'), rollback.index('run_locked_phase restore'))
        gate_helper=(SCRIPT.parents[1]/'deploy/viz002_admin_phase.py').read_text()
        self.assertIn('systemd-analyze', gate_helper)
        self.assertIn('DropInPaths', gate_helper)
        self.assertIn('marker_dev', gate_helper)
        self.assertIn('UnitFileState', gate_helper)
        self.assertIn('ExecCondition', gate_helper)
        transition=(SCRIPT.parents[1]/'tests/systemd_transition_acceptance.py').read_text()
        self.assertIn('shadowed runtime mask', transition)
        self.assertIn('timer-triggered starts', transition)
        self.assertIn('timer service after gate removal', transition)
        self.assertNotIn('systemctl --user disable', deploy + rollback)
        acceptance=(SCRIPT.parents[1]/'VIZ-002-FIX01-ACCEPTANCE.md').read_text()
        self.assertIn('CFI_PREFLIGHT_DIR="/var/lib/cfi-aqm-preflight/<FIX02_COMMIT>"', acceptance)
        self.assertIn('cd "$1" && sha256sum --check deploy/viz002-payload.sha256', acceptance)
        self.assertIn('for script in deploy/grafana-admin-viz002-deploy.sh', acceptance)

    def test_recovery_preserves_owner_group_mode_and_reader_permissions(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp); state=root/'state'; bundle=root/'dashboards'; bundle.mkdir(mode=0o750)
            child=bundle/'panel.json'; child.write_text('{"safe":true}'); os.chmod(child,0o640)
            xattr_supported=False
            if hasattr(os,'setxattr'):
                try: os.setxattr(child,'user.cfi-test',b'preserve-me'); xattr_supported=True
                except OSError: pass
            os.chmod(bundle,0o750)
            before_dir=bundle.stat(); before_file=child.stat()
            snapshot=config_recovery.backup(bundle,state,'permission-case')
            self.assertEqual(snapshot.stat().st_mode & 0o077,0)
            child.write_text('{"changed":true}'); os.chmod(child,0o600)
            (bundle/'extra.json').write_text('{}')
            config_recovery.restore(bundle,state,'permission-case')
            after_dir=bundle.stat(); after_file=child.stat()
            self.assertEqual((after_dir.st_uid,after_dir.st_gid,stat.S_IMODE(after_dir.st_mode)),(before_dir.st_uid,before_dir.st_gid,0o750))
            self.assertEqual((after_file.st_uid,after_file.st_gid,stat.S_IMODE(after_file.st_mode)),(before_file.st_uid,before_file.st_gid,0o640))
            self.assertTrue(os.access(bundle,os.R_OK|os.X_OK))
            self.assertTrue(os.access(child,os.R_OK))
            if xattr_supported: self.assertEqual(os.getxattr(child,'user.cfi-test'),b'preserve-me')
            self.assertFalse((bundle/'extra.json').exists())
            with self.assertRaisesRegex(RuntimeError,'already exists'):
                config_recovery.backup(bundle,state,'permission-case')

    def test_failed_recovery_staging_and_tampered_snapshot_preserve_destination(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp); state=root/'state'; target=root/'dashboards'; target.mkdir()
            (target/'one.json').write_text('old')
            config_recovery.backup(target,state,'atomic-case')
            (target/'one.json').write_text('new')
            with mock.patch.object(config_recovery,'_copy_node',side_effect=OSError('simulated staging failure')):
                with self.assertRaisesRegex(OSError,'simulated staging failure'):
                    config_recovery.restore(target,state,'atomic-case')
            self.assertEqual((target/'one.json').read_text(),'new')
            self.assertTrue(config_recovery._snapshot_path(state,'atomic-case').exists())
            snap=config_recovery._snapshot_path(state,'atomic-case')
            (snap/'object'/'one.json').write_text('tampered')
            with self.assertRaisesRegex(RuntimeError,'content or metadata digest mismatch'):
                config_recovery.restore(target,state,'atomic-case')
            self.assertEqual((target/'one.json').read_text(),'new')

    def test_directory_exchange_failure_exchanges_back_without_losing_live_tree(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp); state=root/'state'; target=root/'dashboards'; target.mkdir()
            (target/'one.json').write_text('before')
            config_recovery.backup(target,state,'exchange-case')
            (target/'one.json').write_text('live candidate')
            real_manifest=config_recovery._tree_manifest
            calls={'count':0}
            def fail_after_exchange(path):
                calls['count']+=1
                if calls['count']==3: raise RuntimeError('injected post-exchange validation failure')
                return real_manifest(path)
            with mock.patch.object(config_recovery,'_tree_manifest',side_effect=fail_after_exchange):
                with self.assertRaisesRegex(RuntimeError,'post-exchange'):
                    config_recovery.restore(target,state,'exchange-case')
            self.assertEqual((target/'one.json').read_text(),'live candidate')
            self.assertTrue(config_recovery._snapshot_path(state,'exchange-case').exists())

    def test_recovery_rejects_symlink_sources_and_atomically_publishes_dashboard_tree(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp); real=root/'real'; real.mkdir(); (real/'a.json').write_text('new')
            link=root/'linked'; link.symlink_to(real, target_is_directory=True)
            with self.assertRaisesRegex(RuntimeError,'symlink'):
                config_recovery.backup(link,root/'state','link-case')
            destination=root/'published'; destination.mkdir(); (destination/'old.json').write_text('old')
            config_recovery.atomic_publish(real,destination)
            self.assertEqual((destination/'a.json').read_text(),'new')
            self.assertFalse((destination/'old.json').exists())
            self.assertFalse(real.exists())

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
        self.assertIn("ExecStart=/usr/bin/python3 /usr/local/lib/cfi-aqm/run_analytics_pipeline.py", pipeline)
        self.assertIn("cfi-aqm-snapshot.service", RUNNER_SCRIPT.read_text())
        self.assertIn("cfi-aqm-analytics-sync.service", RUNNER_SCRIPT.read_text())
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
            self.assertEqual(c.execute("SELECT source_time_status FROM sample_revision").fetchone()[0], "timezone_unconfirmed")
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

    def test_source_timezone_is_not_assumed_for_ambiguous_or_ordinary_wall_times(self):
        for value in ("25-10-2026 02:30:00", "29-03-2026 02:30:00", "30-12-2026 10:30:00"):
            self.assertEqual(syncmod.classify_source_time(value), (None, "timezone_unconfirmed"))
        self.assertEqual(syncmod.classify_source_time("not a source time"), (None, "unparsed"))
        self.assertEqual(syncmod.source_time_local_order("30-12-2026 10:30:00"), "2026-12-30 10:30:00")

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
