# AQM-MET-004-FIX01 deployment recovery

Status: owner-executed procedure only. The failed initial MET-004 publication is recoverable without reinstalling the systemd units or touching the active MET-003 trial. No command below has been run on `dva` by development.

## Failure and recovery scope

The first payload imported `cfi_aqm_sources.metar_analytics`; Python executed `cfi_aqm_sources/__init__.py`, which imports unrelated adapter modules absent from the deployment. FIX01 removes that dependency: the publisher is a standalone standard-library module, installed beside its CLI. The resumed install replaces only those two isolated application files, removes the incomplete package stub, runs the already installed oneshot with the existing sandbox, validates read-only Grafana access, installs the datasource/dashboard, checks Grafana APIs, and enables the previously disabled analytics timer last.

Existing unit files and their systemd hardening are not replaced. The procedure verifies them against the pinned files before use. The production source DB, RAW archive, request gate, MET-003 collector files/timers, municipal services and existing Grafana dashboards are not changed.

## Consolidated owner command

The following command uses the existing staging checkout path reported by the owner. The payload commit is filled in after FIX01 is pushed. Set `GRAFANA_URL` to the already configured local Grafana endpoint if it is not reachable at loopback. The read-only Grafana service-account token is entered without echo and is used only for provisioning API verification.

```sh
set -euo pipefail
COMMIT_SHA='FIX01_COMMIT_SHA'
REPO='/root/cfi-aqm-met004.XWVJQL/repo'
GRAFANA_URL="${GRAFANA_URL:-http://127.0.0.1:3000}"
BACKUP="/var/backups/cfi-aqm-met-004/fix01-$(date -u +%Y%m%dT%H%M%SZ)"

# Confirm the MET-003 timers are active before work and preserve this state.
systemctl is-active --quiet cfi-aqm-metar-collect.timer
systemctl is-active --quiet cfi-aqm-metar-trial-expire.timer

git -C "$REPO" fetch --depth 1 origin "$COMMIT_SHA"
git -C "$REPO" checkout --detach "$COMMIT_SHA"
test "$(git -C "$REPO" rev-parse HEAD)" = "$COMMIT_SHA"
cd "$REPO/gfo-analytics/cfi-air-quality-monitor"
sha256sum -c deploy/met004-payload.sha256

# Save the partially installed isolated publisher, then replace only its two files.
install -d -m 0700 "$BACKUP"
if test -d /opt/cfi-aqm-metar-analytics; then cp -a /opt/cfi-aqm-metar-analytics "$BACKUP/"; fi
for f in /var/lib/cfi-aqm-meteo-analytics/metar-analytics.sqlite3 /etc/grafana/provisioning/datasources/cfi-aqm-metar.yaml /etc/grafana/provisioned-dashboards/cfi-aqm/banja-luka-meteorological-reference.json; do
    if test -e "$f"; then mkdir -p "$BACKUP/files/$(dirname "${f#/}")"; cp -a "$f" "$BACKUP/files/${f#/}"; fi
done
install -o root -g root -m 0755 deploy/sync_metar_analytics.py /opt/cfi-aqm-metar-analytics/sync_metar_analytics.py
install -o root -g root -m 0644 src/metar_analytics.py /opt/cfi-aqm-metar-analytics/metar_analytics.py
rm -f -- /opt/cfi-aqm-metar-analytics/src/cfi_aqm_sources/metar_analytics.py /opt/cfi-aqm-metar-analytics/src/cfi_aqm_sources/__init__.py
rmdir --ignore-fail-on-non-empty /opt/cfi-aqm-metar-analytics/src/cfi_aqm_sources /opt/cfi-aqm-metar-analytics/src

# Verify the installed units are byte-identical to this payload and valid.
cmp -s deploy/cfi-aqm-metar-analytics-sync.service.proposed /etc/systemd/system/cfi-aqm-metar-analytics-sync.service
cmp -s deploy/cfi-aqm-metar-analytics-sync.timer.proposed /etc/systemd/system/cfi-aqm-metar-analytics-sync.timer
systemd-analyze verify /etc/systemd/system/cfi-aqm-metar-analytics-sync.service /etc/systemd/system/cfi-aqm-metar-analytics-sync.timer

# Timer remains disabled here. Run one publication through the existing sandbox.
systemctl start cfi-aqm-metar-analytics-sync.service
test "$(systemctl show -p Result --value cfi-aqm-metar-analytics-sync.service)" = success
python3 - <<'PY'
import sqlite3
p='/var/lib/cfi-aqm-meteo-analytics/metar-analytics.sqlite3'
c=sqlite3.connect(f'file:{p}?mode=ro', uri=True)
assert c.execute('PRAGMA integrity_check').fetchone()[0] == 'ok'
assert c.execute('SELECT count(*) FROM metar_observation').fetchone()[0] >= 0
c.close()
PY
test "$(stat -c '%U:%G:%a' /var/lib/cfi-aqm-meteo-analytics/metar-analytics.sqlite3)" = 'cfi-meteo:grafana:640'
test "$(stat -c '%U:%a' /var/lib/cfi-aqm-meteo-analytics/.staging)" = 'cfi-meteo:700'

# Verify the Grafana identity has read-only access to publication and no access to evidence storage.
sudo -u grafana /usr/bin/python3 - <<'PY'
import sqlite3
p='/var/lib/cfi-aqm-meteo-analytics/metar-analytics.sqlite3'
c=sqlite3.connect(f'file:{p}?mode=ro', uri=True)
c.execute('PRAGMA query_only=ON')
assert c.execute('PRAGMA integrity_check').fetchone()[0] == 'ok'
try:
    c.execute("CREATE TABLE cfi_aqm_write_probe(x)")
except sqlite3.OperationalError:
    pass
else:
    raise SystemExit('Grafana identity unexpectedly has write access')
c.close()
PY
sudo -u grafana test ! -r /var/lib/cfi-aqm-meteo/reference.sqlite3
sudo -u grafana test ! -x /var/lib/cfi-aqm-meteo/raw

# Provision only the new datasource/dashboard, then verify the authenticated API.
install -D -o root -g root -m 0644 grafana/provisioning/datasources/cfi-aqm-metar.yaml /etc/grafana/provisioning/datasources/cfi-aqm-metar.yaml
install -D -o root -g root -m 0644 grafana/dashboards/banja-luka-meteorological-reference.json /etc/grafana/provisioned-dashboards/cfi-aqm/banja-luka-meteorological-reference.json
systemctl restart grafana-server
systemctl is-active --quiet grafana-server
read -r -s -p 'Grafana read-only API token: ' GRAFANA_API_TOKEN
printf '\n'
export GRAFANA_API_TOKEN GRAFANA_URL
python3 - <<'PY'
import json, os, urllib.request
base=os.environ['GRAFANA_URL'].rstrip('/')
token=os.environ['GRAFANA_API_TOKEN']
def get(path):
    req=urllib.request.Request(base+path, headers={'Authorization':'Bearer '+token})
    with urllib.request.urlopen(req, timeout=10) as r:
        return json.load(r)
ds=get('/api/datasources/uid/cfi-aqm-metar-sqlite')
assert ds.get('uid') == 'cfi-aqm-metar-sqlite'
assert ds.get('jsonData',{}).get('path') == 'file:/var/lib/cfi-aqm-meteo-analytics/metar-analytics.sqlite3?mode=ro&_pragma=query_only(1)'
dash=get('/api/dashboards/uid/banja-luka-meteorological-reference')
assert dash.get('dashboard',{}).get('uid') == 'banja-luka-meteorological-reference'
print('Grafana datasource and dashboard API checks: PASS')
PY
unset GRAFANA_API_TOKEN

# Enable periodic publication only after all checks passed; verify MET-003 remains active.
systemctl enable --now cfi-aqm-metar-analytics-sync.timer
systemctl is-active --quiet cfi-aqm-metar-analytics-sync.timer
systemctl is-active --quiet cfi-aqm-metar-collect.timer
systemctl is-active --quiet cfi-aqm-metar-trial-expire.timer
systemctl --no-pager --full status cfi-aqm-metar-analytics-sync.timer cfi-aqm-metar-collect.timer cfi-aqm-metar-trial-expire.timer
```

This resumes the partial installation; it does not recreate accounts, units or the source store. It keeps the existing backup `/var/backups/cfi-aqm-met-004/20261231T181355Z` intact and creates a separate FIX01 backup of the failed isolated application directory.

## Rollback

If FIX01 publication or Grafana validation fails before enabling the timer, leave the analytics timer disabled. Restore the failed app directory from the `fix01-*` backup if needed. The MET-003 timers remain untouched.

After successful activation, rollback is limited to the new MET-004 components: disable/stop `cfi-aqm-metar-analytics-sync.timer` and its service, restore/remove the new datasource and dashboard files based on a separate backup, restore the prior analytics file if one existed, restore the isolated publisher directory from the FIX01 backup, then restart Grafana. Do not remove `/var/lib/cfi-aqm-meteo`, its RAW archive, request gate, or any MET-003 timer/service. Keep the original and FIX01 backups until verification is complete.

## FIX01 rollback to the pre-correction partial state

If the corrected publisher needs to be backed out, use the printed `BACKUP` path from that run. This returns the isolated app directory to the failed-but-preserved state and restores/removes only the analytics DB and new Grafana files touched by the command. Keep the analytics timer disabled and leave all MET-003 services/timers alone.

```sh
set -euo pipefail
BACKUP='/var/backups/cfi-aqm-met-004/fix01-UTC_TIMESTAMP'
systemctl disable --now cfi-aqm-metar-analytics-sync.timer 2>/dev/null || true
systemctl stop cfi-aqm-metar-analytics-sync.service 2>/dev/null || true
for f in /var/lib/cfi-aqm-meteo-analytics/metar-analytics.sqlite3 /etc/grafana/provisioning/datasources/cfi-aqm-metar.yaml /etc/grafana/provisioned-dashboards/cfi-aqm/banja-luka-meteorological-reference.json; do
    saved="$BACKUP/files/${f#/}"
    if test -e "$saved"; then cp -a "$saved" "$f"; else rm -f -- "$f"; fi
done
rm -rf -- /opt/cfi-aqm-metar-analytics
if test -d "$BACKUP/cfi-aqm-metar-analytics"; then cp -a "$BACKUP/cfi-aqm-metar-analytics" /opt/; fi
systemctl restart grafana-server
systemctl is-active --quiet cfi-aqm-metar-collect.timer
systemctl is-active --quiet cfi-aqm-metar-trial-expire.timer
```
