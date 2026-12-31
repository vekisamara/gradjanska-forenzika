# AQM-MET-004-FIX01 deployment recovery

Status: owner-executed procedure only. The failed initial MET-004 publication is recoverable without reinstalling the systemd units or touching the active MET-003 trial. No command below has been run on `dva` by development.

## Failure and recovery scope

The first payload imported `cfi_aqm_sources.metar_analytics`; Python executed `cfi_aqm_sources/__init__.py`, which imports unrelated adapter modules absent from the deployment. FIX01 removes that dependency: the publisher is a standalone standard-library module, installed beside its CLI. The resumed install replaces only those two isolated application files, removes the incomplete package stub, runs the already installed oneshot with the existing sandbox, validates read-only Grafana access, installs the datasource/dashboard, checks Grafana APIs, and enables the previously disabled analytics timer last.

Existing unit files and their systemd hardening are not replaced. The procedure verifies them against the pinned files before use. The production source DB, RAW archive, request gate, MET-003 collector files/timers, municipal services and existing Grafana dashboards are not changed.

## Consolidated owner command

The following command uses the existing staging checkout path reported by the owner and pins FIX01 payload commit `b9aeb865a86d48841c3c164028acfa8161113f4a`. Set `GRAFANA_URL` to the already configured local Grafana endpoint if it is not reachable at loopback. The read-only Grafana service-account token is entered without echo and is used only for provisioning API verification.

```sh
set -euo pipefail
COMMIT_SHA='b9aeb865a86d48841c3c164028acfa8161113f4a'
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
rm -rf -- /opt/cfi-aqm-metar-analytics/src/cfi_aqm_sources /opt/cfi-aqm-metar-analytics/src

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

## AQM-MET-004-FIX02 dashboard-only deployment

This procedure changes only `banja-luka-meteorological-reference.json`, then calls Grafana's dashboard provisioning reload endpoint. It does not restart Grafana, reload datasources, touch the publisher/database, or alter any METAR/municipal timer. Grafana documents `POST /api/admin/provisioning/dashboards/reload` as a provisioning reload that waits for dashboard state to be stored; this Admin API requires HTTP Basic authentication and a Grafana server administrator. See the [Grafana Admin HTTP API](https://grafana.com/docs/grafana/latest/developer-resources/api-reference/http-api/api-legacy/admin/).

The payload commit is pinned to `af432bac2399a5b1b6a01c5a06c3fc1a4a51a7b7`. The owner runs this on `dva` after approval. It keeps a copy of the currently installed dashboard and confirms the three existing METAR timers are active before and after.

```sh
set -euo pipefail
test "$(hostname -s)" = dva
COMMIT='af432bac2399a5b1b6a01c5a06c3fc1a4a51a7b7'
REPO='/root/cfi-aqm-met004.XWVJQL/repo'
GRAFANA_URL="${GRAFANA_URL:-http://192.168.101.136:3000}"
DASH='/etc/grafana/provisioned-dashboards/cfi-aqm/banja-luka-meteorological-reference.json'
BACKUP="/var/backups/cfi-aqm-met-004/fix02-dashboard-$(date -u +%Y%m%dT%H%M%SZ)"

systemctl is-active --quiet cfi-aqm-metar-collect.timer
systemctl is-active --quiet cfi-aqm-metar-trial-expire.timer
systemctl is-active --quiet cfi-aqm-metar-analytics-sync.timer

git -C "$REPO" fetch --depth 1 origin "$COMMIT"
git -C "$REPO" checkout --detach "$COMMIT"
test "$(git -C "$REPO" rev-parse HEAD)" = "$COMMIT"
cd "$REPO/gfo-analytics/cfi-air-quality-monitor"
test -z "$(git -C "$REPO" status --porcelain)"
sha256sum -c deploy/met004-fix02-dashboard.sha256

install -d -m 0700 "$BACKUP"
cp -a "$DASH" "$BACKUP/"
install -o root -g grafana -m 0640 \
  grafana/dashboards/banja-luka-meteorological-reference.json "$DASH"

read -r -p 'Grafana server-admin login: ' GRAFANA_ADMIN_USER
read -r -s -p 'Grafana server-admin password: ' GRAFANA_ADMIN_PASSWORD
printf '\n'
export GRAFANA_URL GRAFANA_ADMIN_USER GRAFANA_ADMIN_PASSWORD
python3 - <<'PY'
import base64, json, os, urllib.request
base=os.environ['GRAFANA_URL'].rstrip('/')
credential=(os.environ['GRAFANA_ADMIN_USER']+':'+os.environ['GRAFANA_ADMIN_PASSWORD']).encode()
auth='Basic '+base64.b64encode(credential).decode()
def request(path, method='GET'):
    req=urllib.request.Request(base+path, method=method,
        headers={'Authorization':auth, 'Accept':'application/json'})
    with urllib.request.urlopen(req, timeout=15) as response:
        payload=response.read()
        return json.loads(payload) if payload else {}
health=request('/api/health')
assert health.get('database') == 'ok', health
reload_result=request('/api/admin/provisioning/dashboards/reload', 'POST')
assert 'message' in reload_result, reload_result
dashboard=request('/api/dashboards/uid/banja-luka-meteorological-reference')
assert dashboard.get('dashboard',{}).get('uid') == 'banja-luka-meteorological-reference'
assert dashboard.get('dashboard',{}).get('refresh') == '5m'
assert dashboard.get('dashboard',{}).get('timezone') == 'utc'
print('Grafana health, dashboard provisioning reload and dashboard API: PASS')
PY
unset GRAFANA_ADMIN_PASSWORD
systemctl is-active --quiet grafana-server
systemctl is-active --quiet cfi-aqm-metar-collect.timer
systemctl is-active --quiet cfi-aqm-metar-trial-expire.timer
systemctl is-active --quiet cfi-aqm-metar-analytics-sync.timer
```

The backup path is printed by the owner shell. After the reload, visually verify the two card rows, latest observation timestamp and age, wind direction against the exact latest original METAR report, neutral coloring and table readability. The script's API check proves provisioning and dashboard availability, not visual acceptance.

### Dashboard-only rollback

```sh
set -euo pipefail
DASH='/etc/grafana/provisioned-dashboards/cfi-aqm/banja-luka-meteorological-reference.json'
BACKUP='/var/backups/cfi-aqm-met-004/fix02-dashboard-UTC_TIMESTAMP'
cp -a "$BACKUP/banja-luka-meteorological-reference.json" "$DASH"
# Authenticate as an existing Grafana server administrator and POST:
# http://192.168.101.136:3000/api/admin/provisioning/dashboards/reload
systemctl is-active --quiet grafana-server
systemctl is-active --quiet cfi-aqm-metar-collect.timer
systemctl is-active --quiet cfi-aqm-metar-trial-expire.timer
systemctl is-active --quiet cfi-aqm-metar-analytics-sync.timer
```

Rollback does not restart Grafana or alter any datasource, analytics data, evidence, publisher or timer.

## AQM-MET-004-FIX03 dashboard-only deployment

This owner-authorized procedure installs only the FIX03 dashboard JSON and reloads dashboard provisioning through the existing Grafana Admin API. It does not restart Grafana and does not modify the datasource, publisher, analytics database, MET-003 service/timers, source evidence, or other dashboards. Do not run it until the owner approves deployment.

The FIX03 payload commit is pinned below. It is a dashboard-only payload; verify the single-file checksum before replacing the installed file. The procedure backs up the current dashboard, confirms all three METAR timers before and after, reloads provisioning, then checks Grafana health and the authenticated dashboard API. The API checks do not prove the Stat panels render correctly; visually inspect direction and gust after an approved deployment.

```sh
set -euo pipefail
test "$(hostname -s)" = dva
COMMIT='4d73aa1c64a495bb97b9307b82b5397e36946b00'
REPO='/root/cfi-aqm-met004.XWVJQL/repo'
GRAFANA_URL="${GRAFANA_URL:-http://192.168.101.136:3000}"
DASH='/etc/grafana/provisioned-dashboards/cfi-aqm/banja-luka-meteorological-reference.json'
BACKUP="/var/backups/cfi-aqm-met-004/fix03-dashboard-$(date -u +%Y%m%dT%H%M%SZ)"

systemctl is-active --quiet cfi-aqm-metar-collect.timer
systemctl is-active --quiet cfi-aqm-metar-trial-expire.timer
systemctl is-active --quiet cfi-aqm-metar-analytics-sync.timer

git -C "$REPO" fetch --depth 1 origin "$COMMIT"
git -C "$REPO" checkout --detach "$COMMIT"
test "$(git -C "$REPO" rev-parse HEAD)" = "$COMMIT"
cd "$REPO/gfo-analytics/cfi-air-quality-monitor"
test -z "$(git -C "$REPO" status --porcelain)"
sha256sum -c deploy/met004-fix02-dashboard.sha256

install -d -m 0700 "$BACKUP"
cp -a "$DASH" "$BACKUP/banja-luka-meteorological-reference.json"
install -o root -g grafana -m 0640 \
  grafana/dashboards/banja-luka-meteorological-reference.json "$DASH"

read -r -p 'Grafana server-admin login: ' GRAFANA_ADMIN_USER
read -r -s -p 'Grafana server-admin password: ' GRAFANA_ADMIN_PASSWORD
printf '\n'
export GRAFANA_URL GRAFANA_ADMIN_USER GRAFANA_ADMIN_PASSWORD
python3 - <<'PY'
import base64, json, os, urllib.request
base=os.environ['GRAFANA_URL'].rstrip('/')
credential=(os.environ['GRAFANA_ADMIN_USER']+':'+os.environ['GRAFANA_ADMIN_PASSWORD']).encode()
auth='Basic '+base64.b64encode(credential).decode()
def request(path, method='GET'):
    req=urllib.request.Request(base+path, method=method,
        headers={'Authorization':auth, 'Accept':'application/json'})
    with urllib.request.urlopen(req, timeout=15) as response:
        payload=response.read()
        return json.loads(payload) if payload else {}
health=request('/api/health')
assert health.get('database') == 'ok', health
result=request('/api/admin/provisioning/dashboards/reload', 'POST')
assert 'message' in result, result
dash=request('/api/dashboards/uid/banja-luka-meteorological-reference')
assert dash.get('dashboard',{}).get('uid') == 'banja-luka-meteorological-reference'
assert dash.get('dashboard',{}).get('refresh') == '5m'
assert dash.get('dashboard',{}).get('timezone') == 'utc'
print('Grafana health, provisioning reload and authenticated dashboard API: PASS')
PY
unset GRAFANA_ADMIN_PASSWORD
systemctl is-active --quiet grafana-server
systemctl is-active --quiet cfi-aqm-metar-collect.timer
systemctl is-active --quiet cfi-aqm-metar-trial-expire.timer
systemctl is-active --quiet cfi-aqm-metar-analytics-sync.timer
printf 'Backup: %s\n' "$BACKUP"
```

After the API checks, confirm in Grafana that the exact latest report `METAR LQBK 311830Z 18015KT CAVOK 16/05 Q1004 NOSIG` yields `180° S` in the direction Stat and `NOT REPORTED` for gust. Check the other direction states when present: VARIABLE, CALM, NOT REPORTED and UNDECODED. No additional API request to AviationWeather.gov is needed; the supplied report is covered by a local fixture.

### FIX03 dashboard-only rollback

Restore the backup created by the deployment command, then use the same authenticated dashboard provisioning reload endpoint. No Grafana restart is needed.

```sh
set -euo pipefail
DASH='/etc/grafana/provisioned-dashboards/cfi-aqm/banja-luka-meteorological-reference.json'
BACKUP='/var/backups/cfi-aqm-met-004/fix03-dashboard-UTC_TIMESTAMP'
install -o root -g grafana -m 0640 \
  "$BACKUP/banja-luka-meteorological-reference.json" "$DASH"
# As a Grafana server administrator, POST to:
# ${GRAFANA_URL:-http://192.168.101.136:3000}/api/admin/provisioning/dashboards/reload
systemctl is-active --quiet grafana-server
systemctl is-active --quiet cfi-aqm-metar-collect.timer
systemctl is-active --quiet cfi-aqm-metar-trial-expire.timer
systemctl is-active --quiet cfi-aqm-metar-analytics-sync.timer
```
