#!/usr/bin/env bash
set -euo pipefail

PROJECT_DIR="${1:?usage: sudo bash verify_viz002_production_readonly.sh PROJECT EXPECTED_COMMIT}"
EXPECTED_COMMIT="${2:?pass the exact reviewed candidate commit}"
SERVICE_USER=cfi-aqm
SERVICE_UID="$(id -u "$SERVICE_USER")"
RUNTIME_DIR="/run/user/$SERVICE_UID"
BUS_SOCKET="$RUNTIME_DIR/bus"
DATA_DIR="/home/cfi-aqm/.local/share/cfi-aqm"
ANALYTICS_DB=/var/lib/cfi-aqm-analytics/analytics.sqlite3

[[ "$(id -u)" -eq 0 ]] || { echo 'Run as root on dva; this script performs read-only checks only.' >&2; exit 1; }
[[ "$(hostname -s)" == dva ]] || { echo 'Refusing to inspect a host other than dva.' >&2; exit 1; }
[[ "$EXPECTED_COMMIT" =~ ^[0-9a-f]{40}$ ]] || { echo 'Expected commit must be a full 40-character hash.' >&2; exit 1; }
[[ -d "$PROJECT_DIR" && ! -L "$PROJECT_DIR" ]] || { echo 'Candidate directory is missing or symlinked.' >&2; exit 1; }

cd "$PROJECT_DIR"
[[ "$(git rev-parse HEAD)" == "$EXPECTED_COMMIT" ]] || { echo 'Candidate checkout commit mismatch.' >&2; exit 1; }
[[ -z "$(git status --porcelain --untracked-files=all)" ]] || { echo 'Candidate checkout is dirty.' >&2; exit 1; }
sha256sum --check deploy/viz002-payload.sha256

echo '== Evidence database and RAW archive =='
/usr/bin/python3 deploy/preflight_readonly.py --data "$DATA_DIR"

echo '== Analytics snapshot freshness and integrity =='
/usr/bin/python3 - "$ANALYTICS_DB" <<'PY'
import datetime as dt, sqlite3, sys, time
path=sys.argv[1]
con=sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=5)
try:
    result=con.execute("PRAGMA integrity_check").fetchone()[0]
    if result != "ok": raise SystemExit(f"analytics integrity_check={result!r}")
    row=con.execute("SELECT value FROM monitor_status WHERE key='sync_completed_at_utc'").fetchone()
    if not row: raise SystemExit('analytics sync_completed_at_utc is missing')
    stamp=dt.datetime.fromisoformat(row[0])
    if stamp.tzinfo is None: raise SystemExit('analytics sync timestamp has no timezone')
    age=time.time()-stamp.timestamp()
    if age < -60 or age > 900: raise SystemExit(f'analytics snapshot is stale or future-dated (age={age:.0f}s)')
    print(f'integrity=ok sync_age_seconds={age:.0f}')
finally:
    con.close()
PY

echo '== Collector, daily and analytics timers =='
run_cfi_systemctl() {
    runuser -u "$SERVICE_USER" -- env "XDG_RUNTIME_DIR=$RUNTIME_DIR" \
      "DBUS_SESSION_BUS_ADDRESS=unix:path=$BUS_SOCKET" systemctl --user "$@"
}
[[ -S "$BUS_SOCKET" ]] || { echo 'cfi-aqm user-manager bus is unavailable.' >&2; exit 1; }
for unit in cfi-aqm-collect.timer cfi-aqm-daily.timer cfi-aqm-analytics-sync.timer; do
    properties="$(run_cfi_systemctl show "$unit" -p ActiveState -p UnitFileState -p LastTriggerUSec --no-pager)"
    printf '%s\n' "$properties" | grep -Fx 'ActiveState=active' >/dev/null || { echo "$unit is not active." >&2; exit 1; }
    printf '%s\n' "$properties" | grep -Fx 'UnitFileState=enabled' >/dev/null || { echo "$unit is not enabled." >&2; exit 1; }
    printf '%s: %s\n' "$unit" "$(tr '\n' ' ' <<< "$properties")"
done

echo '== Deployed Grafana and CFI analytics payload =='
GRAFANA_PACKAGE="$(dpkg-query -W -f='${Version}' grafana)"
PLUGIN_VERSION="$(/usr/bin/python3 -c 'import json; print(json.load(open("/var/lib/grafana/plugins/frser-sqlite-datasource/plugin.json"))["info"]["version"])')"
[[ "$(systemctl is-active grafana-server)" == active ]] || { echo 'grafana-server is not active.' >&2; exit 1; }
[[ "$GRAFANA_PACKAGE" == 13.4.1 ]] || { echo "Unexpected Grafana package version: $GRAFANA_PACKAGE" >&2; exit 1; }
[[ "$PLUGIN_VERSION" == 4.1.3 ]] || { echo "Unexpected SQLite plugin version: $PLUGIN_VERSION" >&2; exit 1; }
for item in secure_pipeline_lock.py viz002_admin_phase.py measurement-contract-v0.2.csv sync_analytics.py run_analytics_pipeline.py; do
    cmp -s "deploy/$item" "/usr/local/lib/cfi-aqm/$item" || { echo "Deployed analytics payload differs: $item" >&2; exit 1; }
done
cmp -s deploy/cfi-aqm-analytics-pipeline.service /etc/systemd/user/cfi-aqm-analytics-pipeline.service || {
    echo 'Deployed analytics pipeline unit differs from the candidate.' >&2; exit 1;
}
for item in air-quality-overview borik-eko-toplane data-integrity-monitoring; do
    cmp -s "grafana/dashboards/$item.json" "/etc/grafana/provisioned-dashboards/cfi-aqm/$item.json" || { echo "Deployed dashboard differs: $item" >&2; exit 1; }
done
EXPECTED_ENDPOINT="$(/usr/bin/python3 deploy/grafana_readiness.py capture --port 3000)"
/usr/bin/python3 deploy/grafana_readiness.py wait --expected "$EXPECTED_ENDPOINT" --timeout 30
printf 'candidate_commit=%s grafana_package=%s sqlite_plugin=%s deployed_payloads=match\n' \
  "$EXPECTED_COMMIT" "$GRAFANA_PACKAGE" "$PLUGIN_VERSION"
echo 'Read-only production verification PASS.'
