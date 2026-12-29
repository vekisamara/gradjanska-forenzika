#!/usr/bin/env bash
set -euo pipefail

# Narrow FIX02 rollout for a host where Grafana 13 and the pinned plugin exist.
# Does not touch Grafana, the collector, source DB, RAW archive, SSH or firewall.
PROJECT_DIR="${1:?usage: sudo bash grafana-admin-fix02-deploy.sh /path/to/cfi-air-quality-monitor}"
SERVICE_USER=cfi-aqm
SERVICE_UID="$(id -u "$SERVICE_USER")"
SERVICE_GROUP="$(id -gn "$SERVICE_USER")"
RUNTIME_DIR="/run/user/$SERVICE_UID"
BUS_SOCKET="$RUNTIME_DIR/bus"
STAGING_DIR=/var/lib/cfi-aqm-staging

test -f "$PROJECT_DIR/deploy/snapshot_source.py"
test -f "$PROJECT_DIR/deploy/sync_analytics.py"
test -S "$BUS_SOCKET" || { echo "Missing user manager bus at $BUS_SOCKET; no changes made." >&2; exit 1; }

run_cfi_systemctl() {
    sudo -u "$SERVICE_USER" env "XDG_RUNTIME_DIR=$RUNTIME_DIR" \
        "DBUS_SESSION_BUS_ADDRESS=unix:path=$BUS_SOCKET" systemctl --user "$@"
}

# The staging DB is private to cfi-aqm; Grafana is not added to this group.
install -d -o "$SERVICE_USER" -g "$SERVICE_GROUP" -m 0700 "$STAGING_DIR"
install -d -o root -g root -m 0755 /usr/local/lib/cfi-aqm
install -o root -g root -m 0644 "$PROJECT_DIR/deploy/snapshot_source.py" /usr/local/lib/cfi-aqm/snapshot_source.py
install -o root -g root -m 0644 "$PROJECT_DIR/deploy/sync_analytics.py" /usr/local/lib/cfi-aqm/sync_analytics.py
install -D -o root -g root -m 0644 "$PROJECT_DIR/deploy/cfi-aqm-snapshot.service" /etc/systemd/user/cfi-aqm-snapshot.service
install -D -o root -g root -m 0644 "$PROJECT_DIR/deploy/cfi-aqm-analytics-sync.service" /etc/systemd/user/cfi-aqm-analytics-sync.service
install -D -o root -g root -m 0644 "$PROJECT_DIR/deploy/cfi-aqm-analytics-sync.timer" /etc/systemd/user/cfi-aqm-analytics-sync.timer
install -D -o root -g root -m 0644 "$PROJECT_DIR/deploy/cfi-aqm-analytics-pipeline.service" /etc/systemd/user/cfi-aqm-analytics-pipeline.service

run_cfi_systemctl daemon-reload
run_cfi_systemctl restart cfi-aqm-analytics-sync.timer
run_cfi_systemctl start cfi-aqm-analytics-pipeline.service
run_cfi_systemctl --no-pager --full status cfi-aqm-snapshot.service cfi-aqm-analytics-sync.service cfi-aqm-analytics-pipeline.service

echo 'FIX02 pipeline deployed. Grafana and collector units were not restarted or modified.'
