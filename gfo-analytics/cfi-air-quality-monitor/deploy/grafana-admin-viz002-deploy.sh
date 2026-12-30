#!/usr/bin/env bash
set -euo pipefail

PROJECT_DIR="${1:?usage: sudo bash grafana-admin-viz002-deploy.sh /path/to/cfi-air-quality-monitor}"
SERVICE_USER=cfi-aqm
SERVICE_UID="$(id -u "$SERVICE_USER")"
RUNTIME_DIR="/run/user/$SERVICE_UID"
BUS_SOCKET="$RUNTIME_DIR/bus"
STATE_DIR=/var/lib/cfi-aqm-grafana-viz002
RECOVERY="$PROJECT_DIR/deploy/grafana_config_recovery.py"
DASH_DIR=/etc/grafana/provisioned-dashboards/cfi-aqm
LIB_DIR=/usr/local/lib/cfi-aqm

[[ "$(id -u)" -eq 0 ]] || { echo 'Run through sudo on dva.' >&2; exit 1; }
for path in "$RECOVERY" "$PROJECT_DIR/deploy/sync_analytics.py" "$PROJECT_DIR/deploy/measurement-contract-v0.2.csv" "$PROJECT_DIR/grafana/dashboards/air-quality-overview.json" "$PROJECT_DIR/grafana/dashboards/borik-eko-toplane.json" "$PROJECT_DIR/grafana/dashboards/data-integrity-monitoring.json"; do
    [[ -f "$path" ]] || { echo "Missing candidate file: $path" >&2; exit 1; }
done
[[ -S "$BUS_SOCKET" ]] || { echo "Missing cfi-aqm user manager bus at $BUS_SOCKET." >&2; exit 1; }
[[ -f /etc/grafana/provisioning/datasources/cfi-aqm.yaml ]] || { echo 'Existing Grafana datasource config missing; refusing deployment.' >&2; exit 1; }
[[ -f /etc/grafana/provisioning/dashboards/cfi-aqm.yaml ]] || { echo 'Existing dashboard provider missing; refusing deployment.' >&2; exit 1; }

run_cfi_systemctl() {
    sudo -u "$SERVICE_USER" env "XDG_RUNTIME_DIR=$RUNTIME_DIR" \
        "DBUS_SESSION_BUS_ADDRESS=unix:path=$BUS_SOCKET" systemctl --user "$@"
}

install -d -o root -g root -m 0700 "$STATE_DIR"
if [[ ! -e "$STATE_DIR/backup-complete" ]]; then
    python3 "$RECOVERY" backup "$LIB_DIR/sync_analytics.py" "$STATE_DIR" sync-script
    python3 "$RECOVERY" backup "$LIB_DIR/measurement-contract-v0.2.csv" "$STATE_DIR" measurement-contract
    python3 "$RECOVERY" backup "$DASH_DIR" "$STATE_DIR" dashboards
    : > "$STATE_DIR/backup-complete"
    chmod 0600 "$STATE_DIR/backup-complete"
fi
rollback_on_error() {
    local rc=$?
    if [[ $rc -ne 0 ]]; then
        python3 "$RECOVERY" restore "$LIB_DIR/sync_analytics.py" "$STATE_DIR" sync-script || true
        python3 "$RECOVERY" restore "$LIB_DIR/measurement-contract-v0.2.csv" "$STATE_DIR" measurement-contract || true
        python3 "$RECOVERY" restore "$DASH_DIR" "$STATE_DIR" dashboards || true
        run_cfi_systemctl start cfi-aqm-analytics-pipeline.service || true
        systemctl restart grafana-server || true
    fi
    exit "$rc"
}
trap rollback_on_error EXIT

install -o root -g root -m 0644 "$PROJECT_DIR/deploy/measurement-contract-v0.2.csv" "$LIB_DIR/.measurement-contract-v0.2.csv.new"
install -o root -g root -m 0644 "$PROJECT_DIR/deploy/sync_analytics.py" "$LIB_DIR/.sync_analytics.py.new"
mv -f "$LIB_DIR/.measurement-contract-v0.2.csv.new" "$LIB_DIR/measurement-contract-v0.2.csv"
mv -f "$LIB_DIR/.sync_analytics.py.new" "$LIB_DIR/sync_analytics.py"
install -d -o root -g grafana -m 0750 "$DASH_DIR"
for name in air-quality-overview borik-eko-toplane data-integrity-monitoring; do
    install -o root -g grafana -m 0640 "$PROJECT_DIR/grafana/dashboards/$name.json" "$DASH_DIR/.$name.json.new"
    mv -f "$DASH_DIR/.$name.json.new" "$DASH_DIR/$name.json"
done
run_cfi_systemctl start cfi-aqm-analytics-pipeline.service
systemctl restart grafana-server
systemctl is-active --quiet grafana-server
run_cfi_systemctl is-enabled --quiet cfi-aqm-analytics-sync.timer
trap - EXIT
echo 'VIZ-002 candidate installed. Collector units and source/RAW evidence were not changed.'
echo "Recovery snapshot: $STATE_DIR"
