# AQM-MET-004 deployment and rollback

Status: proposed, pinned-payload owner execution only. No MET-004 files or units have been installed on `dva`; no live API request is part of this deployment. Keep the active MET-003 LQBK trial and its two timers untouched.

## Preflight and access layout

Confirm the existing `cfi-meteo` account and Grafana group. Confirm the already installed SQLite plugin version remains the accepted `frser-sqlite-datasource` 4.1.3 and Grafana provisioning roots match the paths below. Do not edit source evidence, RAW, request-gate state, MET-003 configuration or timer files.

Confirm `/opt/cfi-aqm-metar-analytics` does not already exist; this isolated directory is new and is the only application directory added by this procedure.

The proposed analytics directory is `/var/lib/cfi-aqm-meteo-analytics`, owner `cfi-meteo`, group `grafana`, mode `2750`. The setgid directory makes the publisher's new file group `grafana`; file mode is `0640`. Grafana therefore reads only the published file. The publisher writes staging files under `.staging/`, mode `0700`, so Grafana cannot read a candidate snapshot before atomic publication. The directory does not link into `/var/lib/cfi-aqm-meteo`. The publisher runs as the existing `cfi-meteo` identity, opens `reference.sqlite3` read-only, and has write access only to the new analytics directory. Provision datasource UID `cfi-aqm-metar-sqlite` with `mode=ro` and `query_only(1)`.

## Pinned install

The deployment payload is pinned to commit `19ff3a9116bd439f93841ff5abf0f1bb0eb2c020`. The exact payload checksum manifest must pass before copying. The command backs up only the dashboard, datasource, new analytics target if present, and new unit files. It does not back up, replace or stop the MET-003 trial files or timers.

```sh
set -euo pipefail
COMMIT_SHA='19ff3a9116bd439f93841ff5abf0f1bb0eb2c020'
WORK=$(mktemp -d /tmp/cfi-aqm-met004.XXXXXX)
git clone --no-checkout https://github.com/vekisamara/gradjanska-forenzika.git "$WORK/repo"
git -C "$WORK/repo" fetch --depth 1 origin "$COMMIT_SHA"
git -C "$WORK/repo" checkout --detach "$COMMIT_SHA"
test "$(git -C "$WORK/repo" rev-parse HEAD)" = "$COMMIT_SHA"
cd "$WORK/repo/gfo-analytics/cfi-air-quality-monitor"
sha256sum -c deploy/met004-payload.sha256
BACKUP="/var/backups/cfi-aqm-met-004/$(date -u +%Y%m%dT%H%M%SZ)"
sudo install -d -m 0700 "$BACKUP"
sudo sh -c 'for f in /etc/grafana/provisioning/datasources/cfi-aqm-metar.yaml /etc/grafana/provisioned-dashboards/cfi-aqm/banja-luka-meteorological-reference.json /etc/systemd/system/cfi-aqm-metar-analytics-sync.service /etc/systemd/system/cfi-aqm-metar-analytics-sync.timer /var/lib/cfi-aqm-meteo-analytics/metar-analytics.sqlite3; do if test -e "$f"; then mkdir -p "$1/$(dirname "$f")"; cp -a "$f" "$1/$f"; fi; done' sh "$BACKUP"
sudo install -d -o cfi-meteo -g grafana -m 2750 /var/lib/cfi-aqm-meteo-analytics
sudo install -d -o root -g root -m 0755 /opt/cfi-aqm-metar-analytics/src/cfi_aqm_sources
sudo install -D -o root -g root -m 0755 deploy/sync_metar_analytics.py /opt/cfi-aqm-metar-analytics/sync_metar_analytics.py
sudo install -D -o root -g root -m 0644 src/cfi_aqm_sources/metar_analytics.py /opt/cfi-aqm-metar-analytics/src/cfi_aqm_sources/metar_analytics.py
sudo install -D -o root -g root -m 0644 src/cfi_aqm_sources/__init__.py /opt/cfi-aqm-metar-analytics/src/cfi_aqm_sources/__init__.py
sudo install -D -o root -g root -m 0644 deploy/cfi-aqm-metar-analytics-sync.service.proposed /etc/systemd/system/cfi-aqm-metar-analytics-sync.service
sudo install -D -o root -g root -m 0644 deploy/cfi-aqm-metar-analytics-sync.timer.proposed /etc/systemd/system/cfi-aqm-metar-analytics-sync.timer
sudo install -D -o root -g root -m 0644 grafana/provisioning/datasources/cfi-aqm-metar.yaml /etc/grafana/provisioning/datasources/cfi-aqm-metar.yaml
sudo install -D -o root -g root -m 0644 grafana/dashboards/banja-luka-meteorological-reference.json /etc/grafana/provisioned-dashboards/cfi-aqm/banja-luka-meteorological-reference.json
sudo systemd-analyze verify /etc/systemd/system/cfi-aqm-metar-analytics-sync.service /etc/systemd/system/cfi-aqm-metar-analytics-sync.timer
sudo systemctl daemon-reload
sudo systemctl start cfi-aqm-metar-analytics-sync.service
sudo systemctl enable --now cfi-aqm-metar-analytics-sync.timer
sudo systemctl restart grafana-server
```

The publisher is installed in its own `/opt/cfi-aqm-metar-analytics` directory so it cannot replace or alter any file used by the active MET-003 runner. The one-shot publisher must report `"status":"PASS"`; verify the target owner/group/mode and run `sqlite3 /var/lib/cfi-aqm-meteo-analytics/metar-analytics.sqlite3 'PRAGMA integrity_check;'` before relying on the dashboard. Verify Grafana can read the target while `cfi-meteo` and Grafana cannot traverse each other's private data paths beyond this publication boundary. Confirm the active MET-003 collection and expiry timers are still in their pre-deployment state.

## Rollback

Use the exact backup directory retained by the owner shell. This rollback only disables the new analytics timer, restores its prior target/configuration files when backups exist, or removes only files created by this deployment. It does not touch source evidence or the MET-003 timers.

```sh
sudo systemctl disable --now cfi-aqm-metar-analytics-sync.timer
sudo systemctl stop cfi-aqm-metar-analytics-sync.service || true
BACKUP='/var/backups/cfi-aqm-met-004/UTC_BACKUP_ID'
for f in /etc/grafana/provisioning/datasources/cfi-aqm-metar.yaml /etc/grafana/provisioned-dashboards/cfi-aqm/banja-luka-meteorological-reference.json /etc/systemd/system/cfi-aqm-metar-analytics-sync.service /etc/systemd/system/cfi-aqm-metar-analytics-sync.timer /var/lib/cfi-aqm-meteo-analytics/metar-analytics.sqlite3; do
  if sudo test -e "$BACKUP/$f"; then
    sudo install -D -o "$(sudo stat -c %U "$BACKUP/$f")" -g "$(sudo stat -c %G "$BACKUP/$f")" -m "$(sudo stat -c %a "$BACKUP/$f")" "$BACKUP/$f" "$f"
  else
    sudo rm -f -- "$f"
  fi
done
sudo systemctl daemon-reload
sudo systemctl restart grafana-server
sudo rm -f -- /opt/cfi-aqm-metar-analytics/sync_metar_analytics.py /opt/cfi-aqm-metar-analytics/src/cfi_aqm_sources/metar_analytics.py /opt/cfi-aqm-metar-analytics/src/cfi_aqm_sources/__init__.py
sudo rmdir /opt/cfi-aqm-metar-analytics/src/cfi_aqm_sources /opt/cfi-aqm-metar-analytics/src /opt/cfi-aqm-metar-analytics
```

Keep the backup until post-rollback provisioning and existing MET-003 timer state are verified. Do not remove the analytics directory or any METAR evidence as part of rollback.
