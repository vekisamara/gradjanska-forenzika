#!/usr/bin/env bash
set -euo pipefail

PROJECT_DIR="${1:?usage: sudo bash grafana-admin-viz002-rollback.sh /path/to/cfi-air-quality-monitor}"
SERVICE_USER=cfi-aqm
SERVICE_UID="$(id -u "$SERVICE_USER")"
RUNTIME_DIR="/run/user/$SERVICE_UID"
BUS_SOCKET="$RUNTIME_DIR/bus"
STATE_DIR=/var/lib/cfi-aqm-grafana-viz002
RECOVERY="$PROJECT_DIR/deploy/grafana_config_recovery.py"
LIB_DIR=/usr/local/lib/cfi-aqm
DASH_DIR=/etc/grafana/provisioned-dashboards/cfi-aqm

[[ "$(id -u)" -eq 0 ]] || { echo 'Run through sudo on dva.' >&2; exit 1; }
[[ -f "$STATE_DIR/backup-complete" ]] || { echo 'No VIZ-002 backup found; refusing rollback.' >&2; exit 1; }
[[ -S "$BUS_SOCKET" ]] || { echo "Missing cfi-aqm user manager bus at $BUS_SOCKET." >&2; exit 1; }
run_cfi_systemctl() {
    sudo -u "$SERVICE_USER" env "XDG_RUNTIME_DIR=$RUNTIME_DIR" \
        "DBUS_SESSION_BUS_ADDRESS=unix:path=$BUS_SOCKET" systemctl --user "$@"
}
python3 "$RECOVERY" restore "$LIB_DIR/sync_analytics.py" "$STATE_DIR" sync-script
python3 "$RECOVERY" restore "$LIB_DIR/measurement-contract-v0.2.csv" "$STATE_DIR" measurement-contract
python3 "$RECOVERY" restore "$DASH_DIR" "$STATE_DIR" dashboards
run_cfi_systemctl start cfi-aqm-analytics-pipeline.service
systemctl restart grafana-server
systemctl is-active --quiet grafana-server
echo 'VIZ-002 rollback complete. Collector units and source/RAW evidence were not changed.'
