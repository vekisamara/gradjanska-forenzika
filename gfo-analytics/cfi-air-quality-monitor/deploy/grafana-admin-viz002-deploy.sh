#!/usr/bin/env bash
set -euo pipefail

PROJECT_DIR="${1:?usage: sudo bash grafana-admin-viz002-deploy.sh PROJECT EXPECTED_COMMIT --owner-approved-pause --owner-approved-auto-recovery}"
EXPECTED_COMMIT="${2:?pass the exact reviewed Git commit hash}"
[[ "${3:-}" == --owner-approved-pause && "${4:-}" == --owner-approved-auto-recovery && $# -eq 4 ]] || {
    echo 'Refusing deployment: explicit owner approval flags for temporary analytics pause and automatic recovery are required.' >&2
    exit 1
}
EXPECTED_HOST=dva
SERVICE_USER=cfi-aqm
SERVICE_UID="$(id -u "$SERVICE_USER")"
SERVICE_GROUP="$(id -gn "$SERVICE_USER")"
RUNTIME_DIR="/run/user/$SERVICE_UID"
BUS_SOCKET="$RUNTIME_DIR/bus"
STATE_ROOT=/var/lib/cfi-aqm-grafana-viz002
DATA_DIR=/var/lib/cfi-aqm-analytics
LOCK_DIR=/var/lib/cfi-aqm-analytics-lock
LIB_DIR=/usr/local/lib/cfi-aqm
DASH_DIR=/etc/grafana/provisioned-dashboards/cfi-aqm
PIPELINE_UNIT=/etc/systemd/user/cfi-aqm-analytics-pipeline.service
RECOVERY="$PROJECT_DIR/deploy/grafana_config_recovery.py"
LOCK_HELPER="$PROJECT_DIR/deploy/secure_pipeline_lock.py"
PHASE_HELPER="$PROJECT_DIR/deploy/viz002_admin_phase.py"

[[ "$(id -u)" -eq 0 ]] || { echo 'Run through sudo on dva.' >&2; exit 1; }
[[ "$(hostname -s)" == "$EXPECTED_HOST" ]] || { echo "Refusing deployment on host $(hostname -s); expected $EXPECTED_HOST." >&2; exit 1; }
[[ "$EXPECTED_COMMIT" =~ ^[0-9a-f]{40}$ ]] || { echo 'Expected commit must be a full 40-character Git hash.' >&2; exit 1; }

python3 - "$PROJECT_DIR" "$EXPECTED_COMMIT" <<'PY'
import stat, subprocess, sys
from pathlib import Path
project=Path(sys.argv[1]).absolute(); expected=sys.argv[2]
if str(project)!=str(project.resolve(strict=True)): raise SystemExit('staging path contains symlink/unresolved components')
for path in (project,*project.parents):
 st=path.lstat()
 if stat.S_ISLNK(st.st_mode) or not stat.S_ISDIR(st.st_mode) or st.st_uid!=0 or st.st_mode&0o022:
  raise SystemExit(f'unsafe root-controlled staging component: {path}')
head=subprocess.check_output(['git','-C',str(project),'rev-parse','HEAD'],text=True).strip()
if head!=expected: raise SystemExit(f'staged Git HEAD {head} differs from approved commit {expected}')
if subprocess.check_output(['git','-C',str(project),'status','--porcelain','--untracked-files=all','--ignore-submodules=none'],text=True): raise SystemExit('staged Git worktree is dirty')
relative=['deploy/viz002-payload.sha256','deploy/grafana-admin-viz002-deploy.sh','deploy/grafana-admin-viz002-rollback.sh','deploy/grafana_config_recovery.py','deploy/sync_analytics.py','deploy/run_analytics_pipeline.py','deploy/secure_pipeline_lock.py','deploy/viz002_admin_phase.py','deploy/measurement-contract-v0.2.csv','deploy/cfi-aqm-analytics-pipeline.service','grafana/dashboards/air-quality-overview.json','grafana/dashboards/borik-eko-toplane.json','grafana/dashboards/data-integrity-monitoring.json']
for item in relative:
 path=project/item; st=path.lstat()
 if stat.S_ISLNK(st.st_mode) or not stat.S_ISREG(st.st_mode) or st.st_uid!=0 or st.st_mode&0o022: raise SystemExit(f'payload is not a secure root-owned regular file: {path}')
remote=subprocess.check_output(['git','-C',str(project),'remote','get-url','origin'],text=True).strip().removesuffix('.git')
if remote!='https://github.com/vekisamara/gradjanska-forenzika': raise SystemExit('staged origin does not match reviewed repository')
PY

cd "$PROJECT_DIR"
sha256sum --check deploy/viz002-payload.sha256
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
run_locked_phase() {
    /usr/bin/python3 "$LOCK_HELPER" run -- /usr/bin/python3 "$PHASE_HELPER" "$@"
}
run_cfi_systemctl is-active --quiet cfi-aqm-analytics-sync.timer || { echo 'Analytics timer is not active; refusing deployment.' >&2; exit 1; }

SNAPSHOT_ID="viz002-${EXPECTED_COMMIT:0:12}-$(date -u +%Y%m%dT%H%M%SZ)-$$"
SNAPSHOT_DIR="$STATE_ROOT/$SNAPSHOT_ID"
[[ ! -L "$STATE_ROOT" ]] || { echo 'Recovery state root is a symlink; refusing.' >&2; exit 1; }
install -d -o root -g root -m 0700 "$STATE_ROOT"
mkdir -m 0700 "$SNAPSHOT_DIR"
backup_one() { python3 "$RECOVERY" backup "$1" "$SNAPSHOT_DIR" "$2" >/dev/null; }
verify_one() { python3 "$RECOVERY" verify "$SNAPSHOT_DIR" unused "$1" >/dev/null; }
backup_one "$LIB_DIR/sync_analytics.py" sync-script
backup_one "$LIB_DIR/run_analytics_pipeline.py" pipeline-runner
backup_one "$LIB_DIR/secure_pipeline_lock.py" lock-helper
backup_one "$LIB_DIR/viz002_admin_phase.py" admin-phase
backup_one "$LIB_DIR/measurement-contract-v0.2.csv" measurement-contract
backup_one "$DASH_DIR" dashboards
backup_one /etc/systemd/user/cfi-aqm-snapshot.service snapshot-unit
backup_one /etc/systemd/user/cfi-aqm-analytics-sync.service sync-unit
backup_one "$PIPELINE_UNIT" pipeline-unit
for key in sync-script pipeline-runner lock-helper admin-phase measurement-contract dashboards snapshot-unit sync-unit pipeline-unit; do verify_one "$key"; done
printf 'commit=%s\nsnapshot_id=%s\ncreated_utc=%s\n' "$EXPECTED_COMMIT" "$SNAPSHOT_ID" "$(date -u +%Y-%m-%dT%H:%M:%SZ)" > "$SNAPSHOT_DIR/complete"
chmod 0600 "$SNAPSHOT_DIR/complete"

PAUSED=0
SNAPSHOT_READY=1
LOCK_READY=0
DRAINED=0
GATED=0
FILES_SWITCHED=0
resume_analytics() {
    run_cfi_systemctl start cfi-aqm-analytics-pipeline.service
    run_cfi_systemctl start cfi-aqm-analytics-sync.timer
    run_cfi_systemctl is-active --quiet cfi-aqm-analytics-sync.timer
    PAUSED=0
    DRAINED=0
}
pause_and_drain() {
    run_cfi_systemctl stop cfi-aqm-analytics-sync.timer
    PAUSED=1
    if [[ $GATED -eq 0 ]]; then
        if [[ $FILES_SWITCHED -eq 1 ]]; then
            run_locked_phase ungate "$PROJECT_DIR" "$SNAPSHOT_DIR" "$RECOVERY"
        fi
        run_locked_phase gate "$PROJECT_DIR" "$SNAPSHOT_DIR" "$RECOVERY"
        GATED=1
    fi
    DRAINED=0
    local attempt active unit
    for attempt in {1..120}; do
        active=0
        for unit in cfi-aqm-snapshot.service cfi-aqm-analytics-sync.service cfi-aqm-analytics-pipeline.service; do
            state="$(run_cfi_systemctl show "$unit" --property=ActiveState --value)" || return 1
            case "$state" in
                active|activating|deactivating) active=1 ;;
                inactive|failed) ;;
                *) echo "Unexpected ActiveState=$state for $unit; refusing to assume it drained." >&2; return 1 ;;
            esac
        done
        jobs="$(run_cfi_systemctl list-jobs --no-legend --no-pager)" || return 1
        for unit in cfi-aqm-snapshot.service cfi-aqm-analytics-sync.service cfi-aqm-analytics-pipeline.service; do
            if awk -v unit="$unit" '$2 == unit {found=1} END {exit !found}' <<< "$jobs"; then active=1; fi
        done
        if [[ $active -eq 0 ]]; then DRAINED=1; return 0; fi
        sleep 1
    done
    echo 'Analytics services did not drain within 120 seconds; leaving timer stopped and effective systemd gates installed.' >&2
    return 1
}
rollback_on_error() {
    local rc=$? recovery_rc=0
    trap - EXIT
    if [[ $rc -ne 0 && $SNAPSHOT_READY -eq 1 ]]; then
        echo "Deployment failed (status $rc); owner-authorized automatic recovery is enabled for this invocation." >&2
        if [[ $DRAINED -eq 0 && $FILES_SWITCHED -eq 1 ]]; then
            pause_and_drain || recovery_rc=1
        elif [[ $DRAINED -eq 0 && $FILES_SWITCHED -eq 0 ]]; then
            run_locked_phase ungate "$PROJECT_DIR" "$SNAPSHOT_DIR" "$RECOVERY" || recovery_rc=$?
        fi
        if [[ $recovery_rc -eq 0 && $FILES_SWITCHED -eq 1 ]]; then
            if [[ $LOCK_READY -eq 1 ]]; then
                run_locked_phase restore "$PROJECT_DIR" "$SNAPSHOT_DIR" "$RECOVERY" || recovery_rc=$?
            else
                CFI_AQM_MAINTENANCE_GATE=1 /usr/bin/python3 "$PHASE_HELPER" restore "$PROJECT_DIR" "$SNAPSHOT_DIR" "$RECOVERY" || recovery_rc=$?
            fi
        fi
        if [[ $recovery_rc -eq 0 && $FILES_SWITCHED -eq 1 ]]; then
            if ! resume_analytics; then
                recovery_rc=1
                echo 'Restoration files recovered but the analytics timer could not be resumed; owner intervention is required.' >&2
            elif ! systemctl restart grafana-server; then
                recovery_rc=1
            fi
        elif [[ $recovery_rc -eq 0 ]]; then
            run_cfi_systemctl start cfi-aqm-analytics-sync.timer || recovery_rc=$?
            run_cfi_systemctl is-active --quiet cfi-aqm-analytics-sync.timer || recovery_rc=$?
            if [[ $recovery_rc -eq 0 ]]; then PAUSED=0; fi
        fi
        if [[ $recovery_rc -ne 0 ]]; then
            echo "Automatic recovery did not complete. Timer remains paused where possible; preserve $SNAPSHOT_DIR and perform owner-directed recovery." >&2
        fi
    fi
    exit "$rc"
}
trap rollback_on_error EXIT

[[ ! -L "$LOCK_DIR" ]] || { echo 'Shared pipeline lock directory is a symlink; refusing transition.' >&2; exit 1; }
install -d -o root -g "$SERVICE_GROUP" -m 0750 "$LOCK_DIR"
python3 "$LOCK_HELPER" init
LOCK_READY=1
pause_and_drain
FILES_SWITCHED=1
run_locked_phase install "$PROJECT_DIR" "$SNAPSHOT_DIR" "$RECOVERY"
run_locked_phase release-new "$PROJECT_DIR" "$SNAPSHOT_DIR" "$RECOVERY"
GATED=0
DRAINED=0
STARTED_EPOCH="$(date -u +%s)"
run_cfi_systemctl start cfi-aqm-analytics-pipeline.service

sudo -u "$SERVICE_USER" /usr/bin/python3 - "$DATA_DIR/analytics.sqlite3" "$STARTED_EPOCH" <<'PY'
import datetime, os, pwd, grp, sqlite3, stat, sys
path=sys.argv[1]; started=int(sys.argv[2]); st=os.lstat(path)
if not stat.S_ISREG(st.st_mode): raise SystemExit('analytics DB is not a regular file')
if st.st_uid != os.getuid() or st.st_gid != grp.getgrnam('grafana').gr_gid or stat.S_IMODE(st.st_mode) != 0o640:
 raise SystemExit('analytics DB ownership or mode is not cfi-aqm:grafana 0640')
con=sqlite3.connect(f'file:{path}?mode=ro',uri=True)
try:
 if con.execute('PRAGMA integrity_check').fetchone()[0] != 'ok': raise SystemExit('analytics integrity_check failed')
 tables={r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
 needed={'acquisition','sample_revision','observation','sample_acquisition','monitor_status','measurement_contract'}
 if not needed <= tables: raise SystemExit(f'analytics schema incomplete: {sorted(needed-tables)}')
 if 'source_time_local_order' not in {r[1] for r in con.execute('PRAGMA table_info(sample_revision)')}: raise SystemExit('source wall-time order column missing')
 if con.execute('SELECT count(*) FROM measurement_contract').fetchone()[0] != 42: raise SystemExit('measurement contract row count is not 42')
 if con.execute("SELECT count(*) FROM measurement_contract WHERE confirmation_status='UNCONFIRMED'").fetchone()[0] != 42: raise SystemExit('measurement contract status changed')
 stamp=con.execute("SELECT value FROM monitor_status WHERE key='sync_completed_at_utc'").fetchone()
 if not stamp or datetime.datetime.fromisoformat(stamp[0]).timestamp() < started: raise SystemExit('fresh analytics generation not verified')
finally: con.close()
PY

run_locked_phase publish "$PROJECT_DIR" "$SNAPSHOT_DIR" "$RECOVERY"
systemctl restart grafana-server
systemctl is-active --quiet grafana-server
GRAFANA_LISTENERS_AFTER="$(ss -H -ltn | awk '$4 ~ /:3000$/ {print $4}' | sort -u)"
[[ "$GRAFANA_LISTENERS_AFTER" == "$GRAFANA_LISTENERS_BEFORE" ]] || { echo 'Grafana listener changed during deployment.' >&2; exit 1; }
run_cfi_systemctl start cfi-aqm-analytics-sync.timer
run_cfi_systemctl is-active --quiet cfi-aqm-analytics-sync.timer
PAUSED=0
trap - EXIT
echo "Candidate files and sanitized analytics generation verified. Snapshot retained: $SNAPSHOT_ID"
echo 'This script result is not runtime acceptance; authenticated Grafana queries/rendering remain owner-side checks.'
