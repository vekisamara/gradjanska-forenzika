#!/usr/bin/env bash
set -euo pipefail

PROJECT_DIR="${1:?usage: sudo bash grafana-admin-viz002-deploy.sh /root/reviewed-project EXPECTED_COMMIT}"
EXPECTED_COMMIT="${2:?pass the exact reviewed Git commit hash for this staged tree}"
EXPECTED_HOST=dva
SERVICE_USER=cfi-aqm
SERVICE_UID="$(id -u "$SERVICE_USER")"
RUNTIME_DIR="/run/user/$SERVICE_UID"
BUS_SOCKET="$RUNTIME_DIR/bus"
STATE_ROOT=/var/lib/cfi-aqm-grafana-viz002
DATA_DIR=/var/lib/cfi-aqm-analytics
LIB_DIR=/usr/local/lib/cfi-aqm
DASH_DIR=/etc/grafana/provisioned-dashboards/cfi-aqm
PIPELINE_UNIT=/etc/systemd/user/cfi-aqm-analytics-pipeline.service
RECOVERY="$PROJECT_DIR/deploy/grafana_config_recovery.py"

[[ "$(id -u)" -eq 0 ]] || { echo 'Run through sudo on dva.' >&2; exit 1; }
[[ "$(hostname -s)" == "$EXPECTED_HOST" ]] || { echo "Refusing deployment on host $(hostname -s); expected $EXPECTED_HOST." >&2; exit 1; }
[[ "$EXPECTED_COMMIT" =~ ^[0-9a-f]{40}$ ]] || { echo 'Expected commit must be a full 40-character Git hash.' >&2; exit 1; }

python3 - "$PROJECT_DIR" "$EXPECTED_COMMIT" <<'PY'
import os, stat, subprocess, sys
from pathlib import Path
project = Path(sys.argv[1]).absolute()
expected = sys.argv[2]
if str(project) != str(project.resolve(strict=True)):
    raise SystemExit('staging path contains a symlink or unresolved component')
for path in (project, *project.parents):
    st = path.lstat()
    if stat.S_ISLNK(st.st_mode) or not stat.S_ISDIR(st.st_mode):
        raise SystemExit(f'unsafe staging path component: {path}')
    if st.st_uid != 0 or st.st_mode & 0o022:
        raise SystemExit(f'staging path must be root-owned and not group/world writable: {path}')
head = subprocess.check_output(['git','-C',str(project),'rev-parse','HEAD'],text=True).strip()
if head != expected:
    raise SystemExit(f'staged Git HEAD {head} differs from reviewed commit {expected}')
if subprocess.check_output(['git','-C',str(project),'status','--porcelain','--untracked-files=all','--ignore-submodules=none'],text=True):
    raise SystemExit('staged Git worktree is dirty')
relative = ['deploy/viz002-payload.sha256','deploy/grafana-admin-viz002-deploy.sh','deploy/grafana-admin-viz002-rollback.sh','deploy/grafana_config_recovery.py','deploy/sync_analytics.py','deploy/run_analytics_pipeline.py','deploy/measurement-contract-v0.2.csv','deploy/cfi-aqm-analytics-pipeline.service','grafana/dashboards/air-quality-overview.json','grafana/dashboards/borik-eko-toplane.json','grafana/dashboards/data-integrity-monitoring.json']
for item in relative:
    path=project/item; st=path.lstat()
    if stat.S_ISLNK(st.st_mode) or not stat.S_ISREG(st.st_mode) or st.st_uid!=0 or st.st_mode&0o022:
        raise SystemExit(f'payload is not a secure root-owned regular file: {path}')
remote = subprocess.check_output(['git','-C',str(project),'remote','get-url','origin'],text=True).strip().removesuffix('.git')
if remote != 'https://github.com/vekisamara/gradjanska-forenzika':
    raise SystemExit('staged origin is not the reviewed public repository')
PY

cd "$PROJECT_DIR"
sha256sum --check deploy/viz002-payload.sha256
for path in deploy/grafana_config_recovery.py deploy/sync_analytics.py deploy/run_analytics_pipeline.py deploy/measurement-contract-v0.2.csv deploy/cfi-aqm-analytics-pipeline.service grafana/dashboards/air-quality-overview.json grafana/dashboards/borik-eko-toplane.json grafana/dashboards/data-integrity-monitoring.json; do
    [[ -f "$PROJECT_DIR/$path" && ! -L "$PROJECT_DIR/$path" ]] || { echo "Unsafe or missing payload: $path" >&2; exit 1; }
done
[[ -S "$BUS_SOCKET" ]] || { echo "Missing cfi-aqm user manager bus at $BUS_SOCKET." >&2; exit 1; }
[[ -f /etc/grafana/provisioning/datasources/cfi-aqm.yaml && ! -L /etc/grafana/provisioning/datasources/cfi-aqm.yaml ]] || { echo 'Existing Grafana datasource config missing or symlinked.' >&2; exit 1; }
grep -Fq 'mode=ro&_pragma=query_only(1)' /etc/grafana/provisioning/datasources/cfi-aqm.yaml || { echo 'Datasource is not the expected read-only datasource.' >&2; exit 1; }
PLUGIN_MANIFEST=/var/lib/grafana/plugins/frser-sqlite-datasource/plugin.json
[[ -f "$PLUGIN_MANIFEST" && ! -L "$PLUGIN_MANIFEST" ]] || { echo 'Pinned SQLite plugin manifest missing or unsafe.' >&2; exit 1; }
[[ "$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["info"]["version"])' "$PLUGIN_MANIFEST")" == 4.1.3 ]] || { echo 'SQLite plugin is not pinned version 4.1.3.' >&2; exit 1; }
GRAFANA_LISTENERS_BEFORE="$(ss -H -ltn | awk '$4 ~ /:3000$/ {print $4}' | sort -u)"
[[ -n "$GRAFANA_LISTENERS_BEFORE" ]] || { echo 'Existing Grafana listener on port 3000 was not found.' >&2; exit 1; }

run_cfi_systemctl() {
    sudo -u "$SERVICE_USER" env "XDG_RUNTIME_DIR=$RUNTIME_DIR" \
        "DBUS_SESSION_BUS_ADDRESS=unix:path=$BUS_SOCKET" systemctl --user "$@"
}

run_cfi_systemctl is-active --quiet cfi-aqm-analytics-sync.timer || { echo 'Analytics timer is not active; refusing deployment.' >&2; exit 1; }
python3 - "$DATA_DIR/pipeline.lock" <<'PYLOCK'
import grp, os, pwd, stat, sys
path=sys.argv[1]; uid=pwd.getpwnam('cfi-aqm').pw_uid; gid=pwd.getpwnam('cfi-aqm').pw_gid
if os.path.lexists(path):
 st=os.lstat(path)
 if not stat.S_ISREG(st.st_mode) or st.st_uid!=uid or st.st_gid!=gid or stat.S_IMODE(st.st_mode)!=0o600:
  raise SystemExit('existing analytics lock file must be regular cfi-aqm primary-group 0600; refusing')
else:
 fd=os.open(path,os.O_CREAT|os.O_EXCL|os.O_RDWR|os.O_NOFOLLOW,0o600)
 try: os.fchown(fd,uid,gid); os.fchmod(fd,0o600); os.fsync(fd)
 finally: os.close(fd)
PYLOCK
SNAPSHOT_ID="viz002-${EXPECTED_COMMIT:0:12}-$(date -u +%Y%m%dT%H%M%SZ)-$$"
SNAPSHOT_DIR="$STATE_ROOT/$SNAPSHOT_ID"
[[ ! -L "$STATE_ROOT" ]] || { echo 'Recovery state root is a symlink; refusing.' >&2; exit 1; }
install -d -o root -g root -m 0700 "$STATE_ROOT"
mkdir -m 0700 "$SNAPSHOT_DIR"
backup_one() { python3 "$RECOVERY" backup "$1" "$SNAPSHOT_DIR" "$2" >/dev/null; }
verify_one() { python3 "$RECOVERY" verify "$SNAPSHOT_DIR" unused "$1" >/dev/null; }
backup_one "$LIB_DIR/sync_analytics.py" sync-script
backup_one "$LIB_DIR/run_analytics_pipeline.py" pipeline-runner
backup_one "$LIB_DIR/measurement-contract-v0.2.csv" measurement-contract
backup_one "$DASH_DIR" dashboards
backup_one "$PIPELINE_UNIT" pipeline-unit
for key in sync-script pipeline-runner measurement-contract dashboards pipeline-unit; do verify_one "$key"; done
printf 'commit=%s\nsnapshot_id=%s\ncreated_utc=%s\n' "$EXPECTED_COMMIT" "$SNAPSHOT_ID" "$(date -u +%Y-%m-%dT%H:%M:%SZ)" > "$SNAPSHOT_DIR/complete"
chmod 0600 "$SNAPSHOT_DIR/complete"
# Finish the current legacy pipeline immediately before installing the shared lock unit.
run_cfi_systemctl start cfi-aqm-analytics-pipeline.service
run_cfi_systemctl is-active --quiet cfi-aqm-analytics-sync.timer || { echo 'Analytics timer became inactive; refusing deployment.' >&2; exit 1; }

LOCK_HELD=0
exec 9>"$DATA_DIR/pipeline.lock"
flock -x 9
LOCK_HELD=1
rollback_on_error() {
    local rc=$? failures=0
    trap - EXIT
    if [[ $rc -ne 0 ]]; then
        echo "Deployment failed (status $rc); attempting metadata-preserving recovery from $SNAPSHOT_DIR." >&2
        if [[ $LOCK_HELD -eq 0 ]]; then flock -x 9; LOCK_HELD=1; fi
        for entry in 'sync-script:/usr/local/lib/cfi-aqm/sync_analytics.py' 'pipeline-runner:/usr/local/lib/cfi-aqm/run_analytics_pipeline.py' 'measurement-contract:/usr/local/lib/cfi-aqm/measurement-contract-v0.2.csv' 'dashboards:/etc/grafana/provisioned-dashboards/cfi-aqm' 'pipeline-unit:/etc/systemd/user/cfi-aqm-analytics-pipeline.service'; do
            key="${entry%%:*}"; path="${entry#*:}"
            if ! python3 "$RECOVERY" restore "$path" "$SNAPSHOT_DIR" "$key"; then
                echo "RECOVERY ERROR: $key at $path was not restored. Snapshot retained at $SNAPSHOT_DIR." >&2
                failures=1
            fi
        done
        if [[ $LOCK_HELD -eq 1 ]]; then flock -u 9; LOCK_HELD=0; fi
        if [[ $failures -eq 0 ]]; then
            if ! run_cfi_systemctl daemon-reload; then echo 'RECOVERY ERROR: user manager daemon-reload failed.' >&2; failures=1; fi
            if [[ $failures -eq 0 ]] && ! run_cfi_systemctl start cfi-aqm-analytics-pipeline.service; then echo 'RECOVERY ERROR: restored analytics pipeline did not complete.' >&2; failures=1; fi
            if [[ $failures -eq 0 ]] && ! systemctl restart grafana-server; then echo 'RECOVERY ERROR: Grafana restart failed.' >&2; failures=1; fi
        fi
        [[ $failures -eq 0 ]] || echo "Manual recovery is required. Do not remove $SNAPSHOT_DIR." >&2
    fi
    exit "$rc"
}
trap rollback_on_error EXIT

install -o root -g root -m 0644 "$PROJECT_DIR/deploy/run_analytics_pipeline.py" "$LIB_DIR/.run_analytics_pipeline.py.new"
mv -f "$LIB_DIR/.run_analytics_pipeline.py.new" "$LIB_DIR/run_analytics_pipeline.py"
install -o root -g root -m 0644 "$PROJECT_DIR/deploy/cfi-aqm-analytics-pipeline.service" "$PIPELINE_UNIT.new"
mv -f "$PIPELINE_UNIT.new" "$PIPELINE_UNIT"
run_cfi_systemctl daemon-reload
install -o root -g root -m 0644 "$PROJECT_DIR/deploy/measurement-contract-v0.2.csv" "$LIB_DIR/.measurement-contract-v0.2.csv.new"
install -o root -g root -m 0644 "$PROJECT_DIR/deploy/sync_analytics.py" "$LIB_DIR/.sync_analytics.py.new"
mv -f "$LIB_DIR/.measurement-contract-v0.2.csv.new" "$LIB_DIR/measurement-contract-v0.2.csv"
mv -f "$LIB_DIR/.sync_analytics.py.new" "$LIB_DIR/sync_analytics.py"
flock -u 9; LOCK_HELD=0
STARTED_EPOCH="$(date -u +%s)"
run_cfi_systemctl start cfi-aqm-analytics-pipeline.service
run_cfi_systemctl is-active --quiet cfi-aqm-analytics-sync.timer || { echo 'Analytics timer is not active after refresh.' >&2; exit 1; }

python3 - "$DATA_DIR/analytics.sqlite3" "$STARTED_EPOCH" <<'PY'
import datetime, os, sqlite3, sys
path=sys.argv[1]; started=int(sys.argv[2])
import pwd, grp, stat
st=os.lstat(path)
if not stat.S_ISREG(st.st_mode): raise SystemExit('analytics DB is not a regular file')
if st.st_uid != pwd.getpwnam('cfi-aqm').pw_uid or st.st_gid != grp.getgrnam('grafana').gr_gid or stat.S_IMODE(st.st_mode) != 0o640:
    raise SystemExit('analytics DB ownership or mode is not cfi-aqm:grafana 0640')
con=sqlite3.connect(f'file:{path}?mode=ro',uri=True)
try:
    if con.execute('PRAGMA integrity_check').fetchone()[0] != 'ok': raise SystemExit('analytics integrity_check failed')
    tables={r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    needed={'acquisition','sample_revision','observation','sample_acquisition','monitor_status','measurement_contract'}
    if not needed <= tables: raise SystemExit(f'analytics schema is incomplete: {sorted(needed-tables)}')
    columns={r[1] for r in con.execute('PRAGMA table_info(sample_revision)')}
    if 'source_time_local_order' not in columns: raise SystemExit('source wall-time order column is missing')
    if con.execute('SELECT count(*) FROM measurement_contract').fetchone()[0] != 42: raise SystemExit('measurement contract row count is not 42')
    if con.execute("SELECT count(*) FROM measurement_contract WHERE confirmation_status='UNCONFIRMED'").fetchone()[0] != 42: raise SystemExit('measurement contract status does not match reviewed baseline')
    stamp=con.execute("SELECT value FROM monitor_status WHERE key='sync_completed_at_utc'").fetchone()
    if not stamp: raise SystemExit('analytics sync completion timestamp is missing')
    completed=datetime.datetime.fromisoformat(stamp[0]).timestamp()
    if completed < started: raise SystemExit('analytics snapshot was not freshly generated after candidate switch')
finally: con.close()
PY
flock -x 9; LOCK_HELD=1
STAGED_DASH_DIR="$(mktemp -d /etc/grafana/provisioned-dashboards/.cfi-aqm-viz002.XXXXXX)"
chown root:grafana "$STAGED_DASH_DIR"; chmod 0750 "$STAGED_DASH_DIR"
for name in air-quality-overview borik-eko-toplane data-integrity-monitoring; do
    install -o root -g grafana -m 0640 "$PROJECT_DIR/grafana/dashboards/$name.json" "$STAGED_DASH_DIR/$name.json"
done
python3 "$RECOVERY" publish "$STAGED_DASH_DIR" "$DASH_DIR" unused
flock -u 9; LOCK_HELD=0
systemctl restart grafana-server
systemctl is-active --quiet grafana-server
GRAFANA_LISTENERS_AFTER="$(ss -H -ltn | awk '$4 ~ /:3000$/ {print $4}' | sort -u)"
[[ "$GRAFANA_LISTENERS_AFTER" == "$GRAFANA_LISTENERS_BEFORE" ]] || { echo 'Grafana listener changed during deployment; rollback will be attempted.' >&2; exit 1; }
flock -u 9
LOCK_HELD=0
trap - EXIT
echo "Candidate files and sanitized analytics generation verified. Snapshot retained: $SNAPSHOT_ID"
echo 'This is not runtime acceptance: authenticated Grafana queries/rendering remain a separate owner-side check.'
