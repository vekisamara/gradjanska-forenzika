# AQM-MET-003 deployment and rollback procedure

Status: proposed, owner-executed only. Never run the activation command without separate owner approval.

## Preflight

The installer is intentionally bound to the existing `dva` paths and refuses to recreate missing state. Confirm `cfi-meteo` exists, has a non-interactive shell, is not UID 0, has no `sudo` command grant, and that the existing root-owned application/config and evidence directories exist. Confirm `live_enabled=false`, station LQBK, interval 900, daily cap 96, two-hour lookback and evidence root `/var/lib/cfi-aqm-meteo`. Review that the accepted two acquisition/RAW blobs and request-gate database exist. The installer refuses if another METAR trial unit already exists or the collector service is active.

## Exact-payload installation

The consolidated owner command below checks out an immutable commit, checks its exact HEAD, verifies `deploy/met003-payload.sha256`, then calls an installer that verifies the manifest again and runs `systemd-analyze verify` before activation. It backs up the existing root-owned config and app files to `/var/backups/cfi-aqm-met-003/<UTC timestamp>`, copies only the pinned runner/reference modules/report/control and units, and preserves the existing database, RAW and request-gate history. It adds a 24-hour UTC deadline and turns on `live_enabled` only when `--activate` is given. The acquisition timer's first run is two minutes after enablement.

After commit `COMMIT_SHA` is substituted with the final AQM-MET-003 commit SHA. Run this single command as owner after approval:

```sh
set -euo pipefail
WORK=$(mktemp -d /tmp/cfi-aqm-met003.XXXXXX)
git clone --no-checkout https://github.com/vekisamara/gradjanska-forenzika.git "$WORK/repo"
git -C "$WORK/repo" fetch --depth 1 origin COMMIT_SHA
git -C "$WORK/repo" checkout --detach COMMIT_SHA
test "$(git -C "$WORK/repo" rev-parse HEAD)" = COMMIT_SHA
cd "$WORK/repo/gfo-analytics/cfi-air-quality-monitor"
sha256sum -c deploy/met003-payload.sha256
sudo /usr/bin/python3 deploy/install_metar_trial.py --payload-root "$PWD" --activate
```

The runtime config, not the developer checkout, supplies paths. The installer does not alter the existing municipal source, analytics, Grafana, account or network setup.

## Observe and verify

```sh
sudo systemctl status cfi-aqm-metar-collect.timer cfi-aqm-metar-trial-expire.timer
sudo systemctl list-timers --all 'cfi-aqm-metar-*'
sudo -u cfi-meteo /usr/bin/python3 /opt/cfi-aqm-metar-reference/metar_trial_summary.py \
  --root /var/lib/cfi-aqm-meteo --gate /var/lib/cfi-aqm-meteo/request-gate.sqlite3 \
  --config /etc/cfi-aqm-meteo/config.json
```

Keep the JSON summary at trial start, after representative timer firings, and after the 24-hour expiry. The final summary should show both timers no longer enabling collection, live access false, request count at or below the 96/day cap, and RAW integrity PASS. The summary is read-only.

## Stop and rollback

To stop early while preserving collected evidence and request-gate history:

```sh
sudo /usr/bin/python3 /opt/cfi-aqm-metar-reference/metar_trial_control.py \
  --stop --config /etc/cfi-aqm-meteo/config.json
sudo systemctl disable --now cfi-aqm-metar-trial-expire.timer
```

For full rollback, use the backup path printed by the installer:

```sh
sudo /usr/bin/python3 /path/to/pinned/checkout/deploy/install_metar_trial.py \
  --payload-root /path/to/pinned/checkout/gfo-analytics/cfi-air-quality-monitor \
  --rollback /var/backups/cfi-aqm-met-003/BACKUP_UTC_ID
```

Rollback stops/disables only the new METAR units, restores the config and overwritten app files from the recorded backup, removes only the four newly created METAR unit files, and reloads systemd. It does not delete or rewrite `/var/lib/cfi-aqm-meteo`. Verify evidence afterward with the read-only command:

```sh
sudo -u cfi-meteo /usr/bin/python3 /opt/cfi-aqm-metar-reference/run_metar_reference.py \
  --config /etc/cfi-aqm-meteo/config.json --verify
```

No account, privileges, collector, analytics, Grafana, firewall or network rollback is performed because this deployment does not change those items.
