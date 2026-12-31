#!/usr/bin/env bash
set -euo pipefail

# Run as administrator on the target host. Never stops or changes collector units.
PROJECT_DIR="${1:?usage: sudo bash grafana-admin-install.sh /path/to/cfi-air-quality-monitor [LOOPBACK|LAN] [local-ipv4]}"
PROFILE="${2:-LOOPBACK}"
REQUESTED_ADDRESS="${3:-}"
PROFILE_HELPER="$PROJECT_DIR/deploy/grafana_bind_profile.py"
SERVICE_USER=cfi-aqm
SERVICE_UID="$(id -u "$SERVICE_USER")"
RUNTIME_DIR="/run/user/$SERVICE_UID"
BUS_SOCKET="$RUNTIME_DIR/bus"
PLUGIN_ID=frser-sqlite-datasource
PLUGIN_VERSION=4.1.3
PLUGIN_URL="https://github.com/fr-ser/grafana-sqlite-datasource/releases/download/v${PLUGIN_VERSION}/frser-sqlite-datasource-${PLUGIN_VERSION}.zip"
PLUGIN_DIR="/var/lib/grafana/plugins/$PLUGIN_ID"
PLUGIN_MANIFEST="$PLUGIN_DIR/plugin.json"
GRAFANA_BIN=/usr/share/grafana/bin/grafana
GRAFANA_HOME=/usr/share/grafana
GRAFANA_CONFIG=/etc/grafana/grafana.ini
GRAFANA_PLUGINS=/var/lib/grafana/plugins
STAGING_DIR=/var/lib/cfi-aqm-staging
STATE_DIR=/var/lib/cfi-aqm-grafana-p1

test -f "$PROJECT_DIR/deploy/sync_analytics.py"
test -f "$PROJECT_DIR/deploy/measurement-contract-v0.2.csv"
test -f "$PROJECT_DIR/deploy/snapshot_source.py"
test -f "$PROJECT_DIR/deploy/run_analytics_pipeline.py"
test -f "$PROJECT_DIR/deploy/secure_pipeline_lock.py"
test -f "$PROJECT_DIR/deploy/viz002_admin_phase.py"
test -f "$PROJECT_DIR/deploy/preflight_readonly.py"
test -f "$PROFILE_HELPER"
test -f "$PROJECT_DIR/grafana/provisioning/datasources/cfi-aqm.yaml"
test -S "$BUS_SOCKET" || { echo "Missing user manager bus at $BUS_SOCKET; stop without changing collector state." >&2; exit 1; }
if [[ -n "$REQUESTED_ADDRESS" ]]; then
    BIND_ADDRESS="$(python3 "$PROFILE_HELPER" "$PROFILE" "$REQUESTED_ADDRESS")"
else
    BIND_ADDRESS="$(python3 "$PROFILE_HELPER" "$PROFILE")"
fi

run_cfi_systemctl() {
    sudo -u "$SERVICE_USER" env "XDG_RUNTIME_DIR=$RUNTIME_DIR" \
        "DBUS_SESSION_BUS_ADDRESS=unix:path=$BUS_SOCKET" systemctl --user "$@"
}

grafana_listener_addresses() {
    ss -H -ltnp | awk '/grafana/ {print $4}' | sort -u
}

assert_grafana_profile_only() {
    local attempt addresses address found_http
    for attempt in {1..20}; do
        addresses="$(grafana_listener_addresses)"
        if [[ -n "$addresses" ]]; then
            found_http=false
            while IFS= read -r address; do
                [[ "$address" == "$BIND_ADDRESS":* ]] || {
                    echo "Grafana listener does not match requested $PROFILE address $BIND_ADDRESS: $address" >&2
                    return 1
                }
                [[ "$address" == "$BIND_ADDRESS":3000 ]] && found_http=true
            done <<< "$addresses"
            [[ "$found_http" == true ]] && return 0
        fi
        sleep 1
    done
    echo "Could not verify a Grafana listener on $BIND_ADDRESS:3000." >&2
    return 1
}

# Refuse to operate on any already exposed Grafana process; do not change it.
existing_grafana_listeners="$(grafana_listener_addresses)"
if [[ -n "$existing_grafana_listeners" ]]; then
    assert_grafana_profile_only || {
        echo 'Existing Grafana listener does not match requested profile; no installer changes made.' >&2
        exit 1
    }
elif systemctl is-active --quiet grafana-server; then
    echo 'Grafana service is active but its listeners cannot be verified; no installer changes made.' >&2
    exit 1
fi

if [[ -f "$PLUGIN_MANIFEST" ]]; then
    installed_version="$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["info"]["version"])' "$PLUGIN_MANIFEST")"
    [[ "$installed_version" == "$PLUGIN_VERSION" ]] || {
        echo "Found $PLUGIN_ID $installed_version; expected pinned $PLUGIN_VERSION. Resolve that installation before continuing." >&2
        exit 1
    }
elif [[ -e "$PLUGIN_DIR" ]]; then
    echo "Incomplete or unmanaged plugin directory exists at $PLUGIN_DIR; refusing to overwrite it." >&2
    exit 1
fi
EXPECTED_REPO='deb [signed-by=/etc/apt/keyrings/grafana.asc] https://apt.grafana.com stable main'
if [[ -f /etc/apt/sources.list.d/grafana.list ]] && ! grep -Fxq "$EXPECTED_REPO" /etc/apt/sources.list.d/grafana.list; then
    echo 'Existing Grafana APT source differs; refusing to overwrite it.' >&2
    exit 1
fi

install -d -o root -g root -m 0700 "$STATE_DIR"
if [[ ! -e "$STATE_DIR/grafana-ini-state-recorded" ]]; then
    if [[ -e /etc/grafana/grafana.ini ]]; then
        cp -a /etc/grafana/grafana.ini "$STATE_DIR/grafana.ini.before-cfi-aqm"
        : > "$STATE_DIR/grafana-ini-existed"
    else
        : > "$STATE_DIR/grafana-ini-was-absent"
    fi
    : > "$STATE_DIR/grafana-ini-state-recorded"
fi

# The package post-install can start Grafana. Install this override before APT.
install -d -o root -g root -m 0755 /etc/systemd/system/grafana-server.service.d
cat > /etc/systemd/system/grafana-server.service.d/10-cfi-aqm-loopback.conf <<EOF
[Service]
Environment="GF_SERVER_HTTP_ADDR=$BIND_ADDRESS"
EOF
chmod 0644 /etc/systemd/system/grafana-server.service.d/10-cfi-aqm-loopback.conf
systemctl daemon-reload

install -d -o root -g root -m 0755 /usr/local/lib/cfi-aqm
install -o root -g root -m 0644 "$PROJECT_DIR/deploy/measurement-contract-v0.2.csv" /usr/local/lib/cfi-aqm/measurement-contract-v0.2.csv
install -o root -g root -m 0644 "$PROJECT_DIR/deploy/sync_analytics.py" /usr/local/lib/cfi-aqm/sync_analytics.py
install -o root -g root -m 0644 "$PROJECT_DIR/deploy/snapshot_source.py" /usr/local/lib/cfi-aqm/snapshot_source.py
install -o root -g root -m 0644 "$PROJECT_DIR/deploy/run_analytics_pipeline.py" /usr/local/lib/cfi-aqm/run_analytics_pipeline.py
install -o root -g root -m 0644 "$PROJECT_DIR/deploy/secure_pipeline_lock.py" /usr/local/lib/cfi-aqm/secure_pipeline_lock.py
install -o root -g root -m 0644 "$PROJECT_DIR/deploy/viz002_admin_phase.py" /usr/local/lib/cfi-aqm/viz002_admin_phase.py

apt-get update
apt-get install -y apt-transport-https wget gnupg
install -d -o root -g root -m 0755 /etc/apt/keyrings
if [[ ! -s /etc/apt/keyrings/grafana.asc ]]; then
    wget -qO /etc/apt/keyrings/grafana.asc https://apt.grafana.com/gpg-full.key
    chmod 0644 /etc/apt/keyrings/grafana.asc
    : > "$STATE_DIR/grafana-key-created-by-cfi-aqm-p1"
fi
if [[ ! -e /etc/apt/sources.list.d/grafana.list ]]; then
    printf '%s\n' "$EXPECTED_REPO" > /etc/apt/sources.list.d/grafana.list
    : > "$STATE_DIR/grafana-repo-created-by-cfi-aqm-p1"
fi
apt-get update
if ! dpkg-query -W -f='${Status}' grafana 2>/dev/null | grep -q 'install ok installed'; then
    : > "$STATE_DIR/grafana-package-installed-by-cfi-aqm-p1"
fi
apt-get install -y grafana
systemctl restart grafana-server
assert_grafana_profile_only || {
    systemctl stop grafana-server || true
    exit 1
}

if [[ ! -f "$PLUGIN_MANIFEST" ]]; then
    : > "$STATE_DIR/sqlite-plugin-installed-by-cfi-aqm-p1"
    "$GRAFANA_BIN" cli --homepath "$GRAFANA_HOME" --config "$GRAFANA_CONFIG" \
        --pluginsDir "$GRAFANA_PLUGINS" --pluginUrl "$PLUGIN_URL" plugins install "$PLUGIN_ID"
fi
installed_version="$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["info"]["version"])' "$PLUGIN_MANIFEST")"
[[ "$installed_version" == "$PLUGIN_VERSION" ]] || {
    echo "Plugin version verification failed: found $installed_version, expected $PLUGIN_VERSION." >&2
    exit 1
}

# Grafana must already have its own group; refuse to change account memberships.
id -Gn grafana | tr ' ' '\n' | grep -qx grafana || {
    echo 'Grafana account is not already in its grafana group; refusing to modify account memberships.' >&2
    exit 1
}
SERVICE_GROUP="$(id -gn "$SERVICE_USER")"
install -d -o "$SERVICE_USER" -g grafana -m 2750 /var/lib/cfi-aqm-analytics
install -d -o root -g "$SERVICE_GROUP" -m 0750 /var/lib/cfi-aqm-analytics-lock
/usr/bin/python3 /usr/local/lib/cfi-aqm/secure_pipeline_lock.py init
install -d -o "$SERVICE_USER" -g "$SERVICE_GROUP" -m 0700 "$STAGING_DIR"
install -d -o root -g grafana -m 0750 /etc/grafana/provisioned-dashboards/cfi-aqm
install -o root -g grafana -m 0640 "$PROJECT_DIR/grafana/provisioning/datasources/cfi-aqm.yaml" /etc/grafana/provisioning/datasources/cfi-aqm.yaml
install -o root -g grafana -m 0640 "$PROJECT_DIR/grafana/provisioning/dashboards/cfi-aqm.yaml" /etc/grafana/provisioning/dashboards/cfi-aqm.yaml
install -o root -g grafana -m 0640 "$PROJECT_DIR"/grafana/dashboards/*.json /etc/grafana/provisioned-dashboards/cfi-aqm/
install -D -o root -g root -m 0644 "$PROJECT_DIR/deploy/cfi-aqm-analytics-sync.service" /etc/systemd/user/cfi-aqm-analytics-sync.service
install -D -o root -g root -m 0644 "$PROJECT_DIR/deploy/cfi-aqm-analytics-sync.timer" /etc/systemd/user/cfi-aqm-analytics-sync.timer
install -D -o root -g root -m 0644 "$PROJECT_DIR/deploy/cfi-aqm-snapshot.service" /etc/systemd/user/cfi-aqm-snapshot.service
install -D -o root -g root -m 0644 "$PROJECT_DIR/deploy/cfi-aqm-analytics-pipeline.service" /etc/systemd/user/cfi-aqm-analytics-pipeline.service

BIND_ADDRESS="$BIND_ADDRESS" python3 <<'PY'
import os
from pathlib import Path
p = Path('/etc/grafana/grafana.ini')
lines = p.read_text().splitlines()
settings = {
    'server': {'http_addr': os.environ['BIND_ADDRESS']},
    'plugins': {'preinstall_disabled': 'true'},
    'auth.anonymous': {'enabled': 'false'},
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
        match = next((i for i in range(start + 1, end) if lines[i].split('=', 1)[0].strip() == key), None)
        rendered = f'{key} = {value}'
        if match is None:
            lines.insert(end, rendered)
            end += 1
        else:
            lines[match] = rendered
p.write_text('\n'.join(lines) + '\n')
PY

systemctl daemon-reload
run_cfi_systemctl daemon-reload
run_cfi_systemctl enable --now cfi-aqm-analytics-sync.timer
run_cfi_systemctl restart cfi-aqm-analytics-sync.timer
run_cfi_systemctl start cfi-aqm-analytics-pipeline.service
systemctl enable --now grafana-server
systemctl restart grafana-server
assert_grafana_profile_only || {
    systemctl stop grafana-server || true
    exit 1
}

echo "Installed pinned $PLUGIN_ID $PLUGIN_VERSION. Grafana listener verified at $BIND_ADDRESS:3000 ($PROFILE)."
echo 'Immediately change the initial Grafana admin password after first login.'
