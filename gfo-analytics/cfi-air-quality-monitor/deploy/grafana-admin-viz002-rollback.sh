#!/usr/bin/env bash
set -euo pipefail

PROJECT_DIR="${1:?usage: sudo bash grafana-admin-viz002-rollback.sh /root/reviewed-project EXPECTED_COMMIT SNAPSHOT_ID}"
EXPECTED_COMMIT="${2:?pass the exact reviewed Git commit hash for this staged tree}"
SNAPSHOT_ID="${3:?pass the exact retained snapshot ID printed by deployment}"
EXPECTED_HOST=dva
SERVICE_USER=cfi-aqm
SERVICE_UID="$(id -u "$SERVICE_USER")"
RUNTIME_DIR="/run/user/$SERVICE_UID"
BUS_SOCKET="$RUNTIME_DIR/bus"
STATE_DIR="/var/lib/cfi-aqm-grafana-viz002/$SNAPSHOT_ID"
DATA_DIR=/var/lib/cfi-aqm-analytics
LIB_DIR=/usr/local/lib/cfi-aqm
DASH_DIR=/etc/grafana/provisioned-dashboards/cfi-aqm
PIPELINE_UNIT=/etc/systemd/user/cfi-aqm-analytics-pipeline.service
RECOVERY="$PROJECT_DIR/deploy/grafana_config_recovery.py"

[[ "$(id -u)" -eq 0 ]] || { echo 'Run through sudo on dva.' >&2; exit 1; }
[[ "$(hostname -s)" == "$EXPECTED_HOST" ]] || { echo "Refusing rollback on host $(hostname -s); expected $EXPECTED_HOST." >&2; exit 1; }
[[ "$EXPECTED_COMMIT" =~ ^[0-9a-f]{40}$ ]] || { echo 'Expected commit must be a full 40-character Git hash.' >&2; exit 1; }
[[ "$SNAPSHOT_ID" =~ ^viz002-[0-9a-f]{12}-[0-9]{8}T[0-9]{6}Z-[0-9]+$ ]] || { echo 'Snapshot ID format is invalid.' >&2; exit 1; }
python3 - "$PROJECT_DIR" "$EXPECTED_COMMIT" <<'PY'
import os, stat, subprocess, sys
from pathlib import Path
project=Path(sys.argv[1]).absolute(); expected=sys.argv[2]
if str(project)!=str(project.resolve(strict=True)): raise SystemExit('staging path contains symlink/unresolved components')
for path in (project,*project.parents):
 st=path.lstat()
 if stat.S_ISLNK(st.st_mode) or not stat.S_ISDIR(st.st_mode) or st.st_uid!=0 or st.st_mode&0o022:
  raise SystemExit(f'unsafe root-controlled staging component: {path}')
head=subprocess.check_output(['git','-C',str(project),'rev-parse','HEAD'],text=True).strip()
if head!=expected: raise SystemExit(f'staged commit {head} differs from reviewed commit {expected}')
if subprocess.check_output(['git','-C',str(project),'status','--porcelain','--untracked-files=all','--ignore-submodules=none'],text=True): raise SystemExit('staged worktree is dirty')
relative=['deploy/viz002-payload.sha256','deploy/grafana-admin-viz002-deploy.sh','deploy/grafana-admin-viz002-rollback.sh','deploy/grafana_config_recovery.py','deploy/sync_analytics.py','deploy/run_analytics_pipeline.py','deploy/measurement-contract-v0.2.csv','deploy/cfi-aqm-analytics-pipeline.service','grafana/dashboards/air-quality-overview.json','grafana/dashboards/borik-eko-toplane.json','grafana/dashboards/data-integrity-monitoring.json']
for item in relative:
 path=project/item; st=path.lstat()
 if stat.S_ISLNK(st.st_mode) or not stat.S_ISREG(st.st_mode) or st.st_uid!=0 or st.st_mode&0o022: raise SystemExit(f'payload is not secure root-owned regular file: {path}')
remote=subprocess.check_output(['git','-C',str(project),'remote','get-url','origin'],text=True).strip().removesuffix('.git')
if remote!='https://github.com/vekisamara/gradjanska-forenzika': raise SystemExit('staged origin does not match reviewed repository')
PY
cd "$PROJECT_DIR"
sha256sum --check deploy/viz002-payload.sha256
python3 - "$STATE_DIR" <<'PYSTATE'
import os, stat, sys
from pathlib import Path
root=Path('/var/lib/cfi-aqm-grafana-viz002')
snap=Path(sys.argv[1])
for path, mode in ((root,0o700),(snap,0o700)):
 st=path.lstat()
 if not stat.S_ISDIR(st.st_mode) or stat.S_ISLNK(st.st_mode) or st.st_uid!=0 or stat.S_IMODE(st.st_mode)!=mode:
  raise SystemExit(f'recovery state path is not root-controlled directory mode {mode:04o}: {path}')
complete=snap/'complete'; st=complete.lstat()
if not stat.S_ISREG(st.st_mode) or st.st_uid!=0 or stat.S_IMODE(st.st_mode)!=0o600:
 raise SystemExit('recovery completion record is not root-owned regular 0600 file')
PYSTATE
[[ -f "$STATE_DIR/complete" && ! -L "$STATE_DIR/complete" ]] || { echo 'No complete retained recovery snapshot; refusing rollback.' >&2; exit 1; }
grep -Fxq "commit=$EXPECTED_COMMIT" "$STATE_DIR/complete" || { echo 'Recovery snapshot belongs to a different candidate commit.' >&2; exit 1; }
grep -Fxq "snapshot_id=$SNAPSHOT_ID" "$STATE_DIR/complete" || { echo 'Recovery snapshot identity mismatch.' >&2; exit 1; }
for key in sync-script pipeline-runner measurement-contract dashboards pipeline-unit; do python3 "$RECOVERY" verify "$STATE_DIR" unused "$key" >/dev/null; done
[[ -S "$BUS_SOCKET" ]] || { echo "Missing cfi-aqm user manager bus at $BUS_SOCKET." >&2; exit 1; }
run_cfi_systemctl() {
    sudo -u "$SERVICE_USER" env "XDG_RUNTIME_DIR=$RUNTIME_DIR" \
        "DBUS_SESSION_BUS_ADDRESS=unix:path=$BUS_SOCKET" systemctl --user "$@"
}
run_cfi_systemctl is-active --quiet cfi-aqm-analytics-sync.timer || { echo 'Analytics timer is not active; refusing rollback.' >&2; exit 1; }
python3 - "$DATA_DIR/pipeline.lock" <<'PYLOCK'
import grp, os, pwd, stat, sys
st=os.lstat(sys.argv[1])
if not stat.S_ISREG(st.st_mode) or st.st_uid!=pwd.getpwnam('cfi-aqm').pw_uid or st.st_gid!=pwd.getpwnam('cfi-aqm').pw_gid or stat.S_IMODE(st.st_mode)!=0o600:
 raise SystemExit('analytics lock file is not regular cfi-aqm primary-group 0600; refusing rollback')
PYLOCK
exec 9>"$DATA_DIR/pipeline.lock"
flock -x 9
failures=0
for entry in 'sync-script:/usr/local/lib/cfi-aqm/sync_analytics.py' 'pipeline-runner:/usr/local/lib/cfi-aqm/run_analytics_pipeline.py' 'measurement-contract:/usr/local/lib/cfi-aqm/measurement-contract-v0.2.csv' 'dashboards:/etc/grafana/provisioned-dashboards/cfi-aqm' 'pipeline-unit:/etc/systemd/user/cfi-aqm-analytics-pipeline.service'; do
    key="${entry%%:*}"; path="${entry#*:}"
    if ! python3 "$RECOVERY" restore "$path" "$STATE_DIR" "$key"; then
        echo "ROLLBACK ERROR: $key at $path was not restored; snapshot retained at $STATE_DIR." >&2
        failures=1
    fi
done
if [[ "$failures" -ne 0 ]]; then
    echo "One or more artifacts failed restoration. Do not remove $STATE_DIR; administrator intervention is required." >&2
    exit 1
fi
flock -u 9
run_cfi_systemctl daemon-reload
run_cfi_systemctl start cfi-aqm-analytics-pipeline.service
systemctl restart grafana-server
systemctl is-active --quiet grafana-server
echo "VIZ-002 artifacts restored from verified snapshot $SNAPSHOT_ID; snapshot retained. Collector and evidence files were not touched."
echo 'Runtime acceptance after rollback remains NOT ASSESSED until the documented read-only checks pass.'
