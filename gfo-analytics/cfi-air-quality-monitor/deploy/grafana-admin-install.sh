#!/usr/bin/env bash
set -euo pipefail

# Run as an administrator on the target host after reviewing every path.
# This does not stop or modify any collector unit, source DB, RAW file, SSH,
# firewall, or network configuration.
PROJECT_DIR="${1:?usage: sudo bash grafana-admin-install.sh /path/to/cfi-air-quality-monitor}"
test -f "$PROJECT_DIR/deploy/sync_analytics.py"
test -f "$PROJECT_DIR/grafana/provisioning/datasources/cfi-aqm.yaml"

install -d -o root -g root -m 0755 /usr/local/lib/cfi-aqm
install -o root -g root -m 0644 "$PROJECT_DIR/deploy/sync_analytics.py" /usr/local/lib/cfi-aqm/sync_analytics.py

apt-get update
apt-get install -y apt-transport-https wget gnupg
install -d -o root -g root -m 0755 /etc/apt/keyrings
wget -qO /etc/apt/keyrings/grafana.asc https://apt.grafana.com/gpg-full.key
chmod 0644 /etc/apt/keyrings/grafana.asc
printf '%s\n' 'deb [signed-by=/etc/apt/keyrings/grafana.asc] https://apt.grafana.com stable main' > /etc/apt/sources.list.d/grafana.list
apt-get update
apt-get install -y grafana
if ! grafana-cli plugins ls | grep -q frser-sqlite-datasource; then
    grafana-cli plugins install frser-sqlite-datasource
fi

# Separate system group: cfi-aqm owns and updates analytics; Grafana can read.
install -d -o cfi-aqm -g grafana -m 2750 /var/lib/cfi-aqm-analytics
usermod -a -G grafana grafana
install -d -o root -g grafana -m 0750 /etc/grafana/provisioned-dashboards/cfi-aqm
install -o root -g grafana -m 0640 "$PROJECT_DIR/grafana/provisioning/datasources/cfi-aqm.yaml" /etc/grafana/provisioning/datasources/cfi-aqm.yaml
install -o root -g grafana -m 0640 "$PROJECT_DIR/grafana/provisioning/dashboards/cfi-aqm.yaml" /etc/grafana/provisioning/dashboards/cfi-aqm.yaml
install -o root -g grafana -m 0640 "$PROJECT_DIR"/grafana/dashboards/*.json /etc/grafana/provisioned-dashboards/cfi-aqm/
install -D -o root -g root -m 0644 "$PROJECT_DIR/deploy/cfi-aqm-analytics-sync.service" /etc/systemd/user/cfi-aqm-analytics-sync.service
install -D -o root -g root -m 0644 "$PROJECT_DIR/deploy/cfi-aqm-analytics-sync.timer" /etc/systemd/user/cfi-aqm-analytics-sync.timer

python3 <<'PY'
from pathlib import Path
p = Path('/etc/grafana/grafana.ini')
lines = p.read_text().splitlines()
settings = {
    'server': {'http_addr': '127.0.0.1'},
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
sudo -u cfi-aqm env XDG_RUNTIME_DIR=/run/user/1001 DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/1001/bus systemctl --user daemon-reload
sudo -u cfi-aqm env XDG_RUNTIME_DIR=/run/user/1001 DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/1001/bus systemctl --user enable --now cfi-aqm-analytics-sync.timer
sudo -u cfi-aqm env XDG_RUNTIME_DIR=/run/user/1001 DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/1001/bus systemctl --user start cfi-aqm-analytics-sync.service
systemctl enable --now grafana-server
systemctl restart grafana-server

echo 'Next: verify localhost listener, datasource, timer and initial admin login; immediately change the initial password in Grafana.'
