#!/usr/bin/env bash
set -euo pipefail

# Roll back only the CFI Grafana layer. The collector units, source DB, RAW
# archive, SSH and firewall are intentionally not referenced by this script.
REMOVE_PACKAGE=false
if [[ "${1:-}" == "--remove-grafana-package" ]]; then REMOVE_PACKAGE=true; fi
SERVICE_USER=cfi-aqm
SERVICE_UID="$(id -u "$SERVICE_USER")"
RUNTIME_DIR="/run/user/$SERVICE_UID"
BUS_SOCKET="$RUNTIME_DIR/bus"
STATE_DIR=/var/lib/cfi-aqm-grafana-p1
GRAFANA_BIN=/usr/share/grafana/bin/grafana
GRAFANA_HOME=/usr/share/grafana
GRAFANA_CONFIG=/etc/grafana/grafana.ini
GRAFANA_PLUGINS=/var/lib/grafana/plugins

if [[ "$REMOVE_PACKAGE" == true && ! -e "$STATE_DIR/grafana-package-installed-by-cfi-aqm-p1" ]]; then
    echo 'Refusing package removal: this deployment did not record installing Grafana.' >&2
    exit 1
fi

run_cfi_systemctl() {
    sudo -u "$SERVICE_USER" env "XDG_RUNTIME_DIR=$RUNTIME_DIR" \
        "DBUS_SESSION_BUS_ADDRESS=unix:path=$BUS_SOCKET" systemctl --user "$@"
}

run_cfi_systemctl disable --now cfi-aqm-analytics-sync.timer || true
run_cfi_systemctl stop cfi-aqm-analytics-pipeline.service cfi-aqm-snapshot.service || true
run_cfi_systemctl stop cfi-aqm-analytics-sync.service || true
systemctl disable --now grafana-server || true

rm -f /etc/grafana/provisioning/datasources/cfi-aqm.yaml
rm -f /etc/grafana/provisioning/dashboards/cfi-aqm.yaml
rm -f /etc/grafana/provisioned-dashboards/cfi-aqm/*.json
rm -f /etc/systemd/user/cfi-aqm-analytics-sync.service /etc/systemd/user/cfi-aqm-analytics-sync.timer
rm -f /etc/systemd/user/cfi-aqm-snapshot.service /etc/systemd/user/cfi-aqm-analytics-pipeline.service
rm -f /usr/local/lib/cfi-aqm/sync_analytics.py
rm -f /usr/local/lib/cfi-aqm/snapshot_source.py
rm -f /var/lib/cfi-aqm-analytics/analytics.sqlite3
if [[ -e "$STATE_DIR/sqlite-plugin-installed-by-cfi-aqm-p1" ]]; then
    if [[ -x "$GRAFANA_BIN" ]]; then
        "$GRAFANA_BIN" cli --homepath "$GRAFANA_HOME" --config "$GRAFANA_CONFIG" \
            --pluginsDir "$GRAFANA_PLUGINS" plugins remove frser-sqlite-datasource || true
    fi
    rm -rf "$GRAFANA_PLUGINS/frser-sqlite-datasource"
fi
rm -f /var/lib/cfi-aqm-staging/collector-snapshot.sqlite3
systemctl daemon-reload
run_cfi_systemctl daemon-reload || true

if [[ "$REMOVE_PACKAGE" == true ]]; then
    apt-get remove -y grafana
    rm -f /etc/systemd/system/grafana-server.service.d/10-cfi-aqm-loopback.conf
    rmdir /etc/systemd/system/grafana-server.service.d 2>/dev/null || true
    if [[ -e "$STATE_DIR/grafana-ini-existed" ]]; then
        cp -a "$STATE_DIR/grafana.ini.before-cfi-aqm" /etc/grafana/grafana.ini
    elif [[ -e "$STATE_DIR/grafana-ini-was-absent" ]]; then
        rm -f /etc/grafana/grafana.ini
    fi
    if [[ -e "$STATE_DIR/grafana-repo-created-by-cfi-aqm-p1" ]]; then
        rm -f /etc/apt/sources.list.d/grafana.list
    fi
    if [[ -e "$STATE_DIR/grafana-key-created-by-cfi-aqm-p1" ]]; then
        rm -f /etc/apt/keyrings/grafana.asc
    fi
    rm -rf "$STATE_DIR"
    systemctl daemon-reload
fi

echo 'Grafana layer rollback complete. Collector service, timer, source DB and RAW archive were not changed.'
