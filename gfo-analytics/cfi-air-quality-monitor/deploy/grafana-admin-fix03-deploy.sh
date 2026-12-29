#!/usr/bin/env bash
set -euo pipefail

PROJECT_DIR="${1:?usage: sudo bash grafana-admin-fix03-deploy.sh /path/to/cfi-air-quality-monitor [LOOPBACK|LAN] [local-ipv4]}"
PROFILE="${2:-LOOPBACK}"
REQUESTED_ADDRESS="${3:-}"
HELPER="$PROJECT_DIR/deploy/grafana_bind_profile.py"
RECOVERY="$PROJECT_DIR/deploy/grafana_config_recovery.py"
STATE_DIR=/var/lib/cfi-aqm-grafana-fix03
DATASOURCE=/etc/grafana/provisioning/datasources/cfi-aqm.yaml
DASH_PROVIDER=/etc/grafana/provisioning/dashboards/cfi-aqm.yaml
DASH_DIR=/etc/grafana/provisioned-dashboards/cfi-aqm
INI=/etc/grafana/grafana.ini
DROPIN=/etc/systemd/system/grafana-server.service.d/10-cfi-aqm-loopback.conf

test -f "$HELPER"
test -f "$RECOVERY"
if [[ -n "$REQUESTED_ADDRESS" ]]; then
    BIND_ADDRESS="$(python3 "$HELPER" "$PROFILE" "$REQUESTED_ADDRESS")"
else
    BIND_ADDRESS="$(python3 "$HELPER" "$PROFILE")"
fi
for file in "$PROJECT_DIR/grafana/provisioning/datasources/cfi-aqm.yaml" \
            "$PROJECT_DIR/grafana/provisioning/dashboards/cfi-aqm.yaml" \
            "$PROJECT_DIR/grafana/dashboards/air-quality-overview.json" \
            "$PROJECT_DIR/grafana/dashboards/borik-eko-toplane.json" \
            "$PROJECT_DIR/grafana/dashboards/data-integrity-monitoring.json"; do
    test -f "$file"
done
[[ "$(id -u)" -eq 0 ]] || { echo 'Run as root via sudo.' >&2; exit 1; }
[[ -f /var/lib/grafana/plugins/frser-sqlite-datasource/plugin.json ]] || {
    echo 'Pinned SQLite plugin is missing; use the clean install script first.' >&2; exit 1;
}
plugin_version="$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["info"]["version"])' /var/lib/grafana/plugins/frser-sqlite-datasource/plugin.json)"
[[ "$plugin_version" == 4.1.3 ]] || { echo "Unexpected SQLite plugin version: $plugin_version" >&2; exit 1; }

backup_item() {
    python3 "$RECOVERY" backup "$1" "$STATE_DIR" "$2"
}
restore_on_failure() {
    python3 "$RECOVERY" restore "$1" "$STATE_DIR" "$2"
}

install -d -o root -g root -m 0700 "$STATE_DIR"
if [[ ! -e "$STATE_DIR/backup-complete" ]]; then
    rm -rf "$STATE_DIR"/*.before "$STATE_DIR"/*.present "$STATE_DIR"/*.absent
    backup_item "$INI" grafana-ini
    backup_item "$DROPIN" listener-dropin
    backup_item "$DATASOURCE" datasource
    backup_item "$DASH_PROVIDER" dashboard-provider
    backup_item "$DASH_DIR" dashboards
    : > "$STATE_DIR/backup-complete"
fi

rollback() {
    restore_on_failure "$INI" grafana-ini
    restore_on_failure "$DROPIN" listener-dropin
    restore_on_failure "$DATASOURCE" datasource
    restore_on_failure "$DASH_PROVIDER" dashboard-provider
    restore_on_failure "$DASH_DIR" dashboards
    systemctl daemon-reload
    systemctl restart grafana-server || true
}
trap 'rc=$?; if [[ $rc -ne 0 ]]; then rollback; fi' EXIT

install -d -o root -g root -m 0755 "$(dirname "$DROPIN")"
cat > "$DROPIN" <<EOF
[Service]
Environment="GF_SERVER_HTTP_ADDR=$BIND_ADDRESS"
EOF
chmod 0644 "$DROPIN"
install -o root -g root -m 0644 "$PROJECT_DIR/grafana/provisioning/datasources/cfi-aqm.yaml" "$DATASOURCE"
install -o root -g root -m 0644 "$PROJECT_DIR/grafana/provisioning/dashboards/cfi-aqm.yaml" "$DASH_PROVIDER"
install -d -o root -g grafana -m 0750 "$DASH_DIR"
install -o root -g grafana -m 0640 "$PROJECT_DIR"/grafana/dashboards/*.json "$DASH_DIR/"

BIND_ADDRESS="$BIND_ADDRESS" python3 - "$INI" <<'PY'
import os
import sys
from pathlib import Path

path = Path(sys.argv[1])
lines = path.read_text().splitlines() if path.exists() else []
settings = {
    'server': {'http_addr': os.environ['BIND_ADDRESS']},
    'auth.anonymous': {'enabled': 'false'},
    'plugins': {'preinstall_disabled': 'true'},
    'plugin.frser-sqlite-datasource': {
        'unsafe_allow_attach_limit_above_zero': 'false',
        'unsafe_disable_query_only_path_option': 'false',
        'unsafe_disable_security_blocklist': 'false',
        'unsafe_disable_grafana_internal_blocklist': 'false',
    },
}
for section, values in settings.items():
    header = '[' + section + ']'
    try:
        start = next(i for i, line in enumerate(lines) if line.strip() == header)
        end = next((i for i in range(start + 1, len(lines)) if lines[i].lstrip().startswith('[')), len(lines))
    except StopIteration:
        lines.extend(['', header])
        start, end = len(lines) - 1, len(lines)
    for key, value in values.items():
        found = next((i for i in range(start + 1, end) if lines[i].split('=', 1)[0].strip() == key), None)
        rendered = f'{key} = {value}'
        if found is None:
            lines.insert(end, rendered)
            end += 1
        else:
            lines[found] = rendered
path.write_text('\n'.join(lines) + '\n')
PY

systemctl daemon-reload
systemctl restart grafana-server
for attempt in {1..20}; do
    listeners="$(ss -H -ltnp | awk '/grafana/ {print $4}' | sort -u)"
    if grep -Fxq "$BIND_ADDRESS:3000" <<< "$listeners" && [[ "$(wc -l <<< "$listeners")" -eq 1 ]]; then
        trap - EXIT
        echo "FIX03 dashboard/config deployment complete: $PROFILE $BIND_ADDRESS:3000"
        exit 0
    fi
    sleep 1
done
echo "Grafana listener did not match the requested profile $PROFILE ($BIND_ADDRESS:3000)." >&2
exit 1
