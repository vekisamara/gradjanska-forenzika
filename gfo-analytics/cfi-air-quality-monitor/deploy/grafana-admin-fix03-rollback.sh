#!/usr/bin/env bash
set -euo pipefail

STATE_DIR=/var/lib/cfi-aqm-grafana-fix03
[[ "$(id -u)" -eq 0 ]] || { echo 'Run as root via sudo.' >&2; exit 1; }
[[ -e "$STATE_DIR/backup-complete" ]] || { echo 'No FIX03 recovery snapshot exists.' >&2; exit 1; }

PROJECT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
RECOVERY="$PROJECT_DIR/grafana_config_recovery.py"
[[ -f "$RECOVERY" ]] || { echo 'Missing FIX03 recovery helper.' >&2; exit 1; }
restore_item() {
    python3 "$RECOVERY" restore "$1" "$STATE_DIR" "$2"
}

restore_item /etc/grafana/grafana.ini grafana-ini
restore_item /etc/systemd/system/grafana-server.service.d/10-cfi-aqm-loopback.conf listener-dropin
restore_item /etc/grafana/provisioning/datasources/cfi-aqm.yaml datasource
restore_item /etc/grafana/provisioning/dashboards/cfi-aqm.yaml dashboard-provider
restore_item /etc/grafana/provisioned-dashboards/cfi-aqm dashboards
systemctl daemon-reload
systemctl restart grafana-server
echo 'FIX03 Grafana configuration and provisioning restored from the local root-only recovery snapshot.'
