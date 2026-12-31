#!/usr/bin/env bash
set -euo pipefail

PROJECT_DIR="${1:?usage: sudo bash grafana-admin-viz002-rollback.sh PROJECT EXPECTED_COMMIT SNAPSHOT_ID --owner-approved-rollback --owner-approved-pause}"
EXPECTED_COMMIT="${2:?pass the exact reviewed Git commit hash}"
SNAPSHOT_ID="${3:?pass the exact retained recovery snapshot ID}"
[[ "${4:-}" == --owner-approved-rollback && "${5:-}" == --owner-approved-pause && $# -eq 5 ]] || {
    echo 'Refusing rollback: separate explicit owner approval for production rollback and analytics pause is required.' >&2
    exit 1
}
EXPECTED_HOST=dva
SERVICE_USER=cfi-aqm
SERVICE_UID="$(id -u "$SERVICE_USER")"
SERVICE_GROUP="$(id -gn "$SERVICE_USER")"
RUNTIME_DIR="/run/user/$SERVICE_UID"
BUS_SOCKET="$RUNTIME_DIR/bus"
STATE_ROOT=/var/lib/cfi-aqm-grafana-viz002
STATE_DIR="$STATE_ROOT/$SNAPSHOT_ID"
LOCK_HELPER="$PROJECT_DIR/deploy/secure_pipeline_lock.py"
PHASE_HELPER="$PROJECT_DIR/deploy/viz002_admin_phase.py"
RECOVERY="$PROJECT_DIR/deploy/grafana_config_recovery.py"

[[ "$(id -u)" -eq 0 ]] || { echo 'Run through sudo on dva.' >&2; exit 1; }
[[ "$(hostname -s)" == "$EXPECTED_HOST" ]] || { echo "Refusing rollback on host $(hostname -s); expected $EXPECTED_HOST." >&2; exit 1; }
[[ "$EXPECTED_COMMIT" =~ ^[0-9a-f]{40}$ ]] || { echo 'Expected commit must be a full 40-character Git hash.' >&2; exit 1; }
[[ "$SNAPSHOT_ID" =~ ^viz002-[0-9a-f]{12}-[0-9]{8}T[0-9]{6}Z-[0-9]+$ ]] || { echo 'Snapshot ID format is invalid.' >&2; exit 1; }
python3 - "$PROJECT_DIR" "$EXPECTED_COMMIT" <<'PY'
import stat, subprocess, sys
from pathlib import Path
p=Path(sys.argv[1]).absolute(); expected=sys.argv[2]
if str(p)!=str(p.resolve(strict=True)): raise SystemExit('staging path contains symlink/unresolved components')
for q in (p,*p.parents):
 s=q.lstat()
 if stat.S_ISLNK(s.st_mode) or not stat.S_ISDIR(s.st_mode) or s.st_uid!=0 or s.st_mode&0o022: raise SystemExit(f'unsafe root-controlled staging component: {q}')
if subprocess.check_output(['git','-C',str(p),'rev-parse','HEAD'],text=True).strip()!=expected: raise SystemExit('staged commit differs from approved commit')
if subprocess.check_output(['git','-C',str(p),'status','--porcelain','--untracked-files=all','--ignore-submodules=none'],text=True): raise SystemExit('staged worktree is dirty')
items=['deploy/viz002-payload.sha256','deploy/grafana-admin-viz002-deploy.sh','deploy/grafana-admin-viz002-rollback.sh','deploy/grafana_readiness.py','deploy/grafana_config_recovery.py','deploy/sync_analytics.py','deploy/run_analytics_pipeline.py','deploy/secure_pipeline_lock.py','deploy/viz002_admin_phase.py','deploy/measurement-contract-v0.2.csv','deploy/cfi-aqm-analytics-pipeline.service','grafana/dashboards/air-quality-overview.json','grafana/dashboards/borik-eko-toplane.json','grafana/dashboards/data-integrity-monitoring.json']
for item in items:
 q=p/item; s=q.lstat()
 if stat.S_ISLNK(s.st_mode) or not stat.S_ISREG(s.st_mode) or s.st_uid!=0 or s.st_mode&0o022: raise SystemExit(f'unsafe payload file: {q}')
remote=subprocess.check_output(['git','-C',str(p),'remote','get-url','origin'],text=True).strip().removesuffix('.git')
if remote!='https://github.com/vekisamara/gradjanska-forenzika': raise SystemExit('staged origin does not match reviewed repository')
PY
cd "$PROJECT_DIR"
sha256sum --check deploy/viz002-payload.sha256

python3 - "$STATE_ROOT" "$STATE_DIR" "$EXPECTED_COMMIT" "$SNAPSHOT_ID" <<'PY'
import stat,sys
from pathlib import Path
root,snap=map(Path,sys.argv[1:3])
for p in (root,snap):
 s=p.lstat()
 if not stat.S_ISDIR(s.st_mode) or stat.S_ISLNK(s.st_mode) or s.st_uid!=0 or stat.S_IMODE(s.st_mode)!=0o700: raise SystemExit(f'unsafe private recovery directory: {p}')
f=snap/'complete'; s=f.lstat()
if not stat.S_ISREG(s.st_mode) or s.st_uid!=0 or stat.S_IMODE(s.st_mode)!=0o600: raise SystemExit('unsafe recovery completion record')
lines=f.read_text().splitlines()
if f'commit={sys.argv[3]}' not in lines or f'snapshot_id={sys.argv[4]}' not in lines: raise SystemExit('snapshot identity or reviewed commit mismatch')
PY
for key in sync-script pipeline-runner lock-helper admin-phase measurement-contract dashboards snapshot-unit sync-unit pipeline-unit; do python3 "$RECOVERY" verify "$STATE_DIR" unused "$key" >/dev/null; done
[[ -S "$BUS_SOCKET" ]] || { echo "Missing cfi-aqm user manager bus at $BUS_SOCKET." >&2; exit 1; }
run_cfi_systemctl() {
    sudo -u "$SERVICE_USER" env "XDG_RUNTIME_DIR=$RUNTIME_DIR" \
        "DBUS_SESSION_BUS_ADDRESS=unix:path=$BUS_SOCKET" systemctl --user "$@"
}
run_cfi_systemctl is-active --quiet cfi-aqm-analytics-sync.timer || { echo 'Analytics timer is not active; refusing rollback.' >&2; exit 1; }

run_cfi_systemctl stop cfi-aqm-analytics-sync.timer
run_locked_phase() {
    /usr/bin/python3 "$LOCK_HELPER" run -- /usr/bin/python3 "$PHASE_HELPER" "$@"
}
run_locked_phase gate "$PROJECT_DIR" "$STATE_DIR" "$RECOVERY"
for attempt in {1..120}; do
    active=0
    for unit in cfi-aqm-snapshot.service cfi-aqm-analytics-sync.service cfi-aqm-analytics-pipeline.service; do
        state="$(run_cfi_systemctl show "$unit" --property=ActiveState --value)" || { echo "Could not inspect ActiveState for $unit; timer remains stopped and transition gates remain installed." >&2; exit 1; }
        case "$state" in
            active|activating|deactivating) active=1 ;;
            inactive|failed) ;;
            *) echo "Unexpected ActiveState=$state for $unit; timer remains stopped and transition gates remain installed." >&2; exit 1 ;;
        esac
    done
    jobs="$(run_cfi_systemctl list-jobs --no-legend --no-pager)" || { echo 'Could not inspect pending jobs; timer remains stopped and transition gates remain installed.' >&2; exit 1; }
    for unit in cfi-aqm-snapshot.service cfi-aqm-analytics-sync.service cfi-aqm-analytics-pipeline.service; do
        if awk -v unit="$unit" '$2 == unit {found=1} END {exit !found}' <<< "$jobs"; then active=1; fi
    done
    [[ $active -eq 0 ]] && break
    [[ $attempt -lt 120 ]] || { echo 'Analytics services did not drain; timer remains stopped and transition gates remain installed.' >&2; exit 1; }
    sleep 1
done

run_locked_phase restore "$PROJECT_DIR" "$STATE_DIR" "$RECOVERY"
run_cfi_systemctl start cfi-aqm-analytics-pipeline.service
run_cfi_systemctl show cfi-aqm-analytics-pipeline.service --property=Result --value | grep -Fx success >/dev/null
run_cfi_systemctl start cfi-aqm-analytics-sync.timer
run_cfi_systemctl is-active --quiet cfi-aqm-analytics-sync.timer
GRAFANA_EXPECTED_ENDPOINT="$(python3 "$PROJECT_DIR/deploy/grafana_readiness.py" capture --port 3000)"
systemctl restart grafana-server
systemctl is-active --quiet grafana-server
python3 "$PROJECT_DIR/deploy/grafana_readiness.py" wait --expected "$GRAFANA_EXPECTED_ENDPOINT" --timeout 30
echo "VIZ-002 artifacts restored from verified snapshot $SNAPSHOT_ID; snapshot retained. Collector and evidence files were not touched."
echo 'Runtime acceptance after rollback remains NOT ASSESSED until documented read-only checks pass.'
