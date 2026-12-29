# CFI AQM Grafana deployment v0.1

## Preflight record

Read-only preflight on 2026-12-29 found approximately 187 GiB free on `/home` and 13 GiB available RAM. Grafana was not installed. Existing CFI Docker services were active, so this deployment uses the official Debian package rather than adding another container. The existing collector account is private to its owner; the service and timer status must be captured by the owner after deployment. No collector service, source database, RAW file, firewall rule, SSH setting or network setting is changed by this plan.

## Install on the HP laptop

Make an isolated deployment checkout on the HP laptop (do not reuse the collector's working tree):

```sh
git clone --single-branch --branch dev/cfi-aqm-grafana-001 \
  https://github.com/vekisamara/gradjanska-forenzika.git "$HOME/cfi-aqm-grafana-deploy"
cd "$HOME/cfi-aqm-grafana-deploy"
```

Then run the installer as the computer administrator:

```sh
sudo bash gfo-analytics/cfi-air-quality-monitor/deploy/grafana-admin-install.sh "$PWD/gfo-analytics/cfi-air-quality-monitor"
```

Before installation, first capture the existing collector state and run this strictly read-only source/archive check as `cfi-aqm`:

```sh
df -h /home
free -h
sudo -u cfi-aqm env XDG_RUNTIME_DIR=/run/user/1001 DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/1001/bus systemctl --user list-timers --all
sudo -u cfi-aqm /usr/bin/python3 "$HOME/cfi-aqm-grafana-deploy/gfo-analytics/cfi-air-quality-monitor/deploy/preflight_readonly.py" --data /home/cfi-aqm/.local/share/cfi-aqm
```

The preflight prints aggregate counts, integrity status and free space only. It opens SQLite with `mode=ro`, never changes the journal mode, and hashes the RAW archive without publishing its content. Stop and investigate if `ok` is false; retain the output privately until sanitized.

The script installs Grafana OSS from Grafana Labs' signed stable APT repository, installs `frser-sqlite-datasource`, provisions dashboards/data source, and starts only the new analytics timer and `grafana-server`. It does not grant sudo to `cfi-aqm`. Review the script and verify these conditions after it finishes:

```sh
sudo systemctl --no-pager --full status grafana-server
sudo ss -ltnp | grep '127.0.0.1:3000'
sudo -u grafana test ! -r /home/cfi-aqm/.local/share/cfi-aqm/aqm.sqlite3
sudo -u grafana test ! -r /home/cfi-aqm/.local/share/cfi-aqm/raw
sudo -u grafana test -r /var/lib/cfi-aqm-analytics/analytics.sqlite3
sudo -u cfi-aqm env XDG_RUNTIME_DIR=/run/user/1001 DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/1001/bus systemctl --user list-timers --all
sudo -u cfi-aqm env XDG_RUNTIME_DIR=/run/user/1001 DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/1001/bus systemctl --user status cfi-aqm-analytics-sync.timer cfi-aqm-analytics-sync.service --no-pager
```

If the UID differs from `1001`, replace it with `id -u cfi-aqm`. The existing collector account has no sudo rights; these commands run as administrator only where explicitly prefixed with `sudo`.

Open Grafana at `http://127.0.0.1:3000`. On first login, use the package's initial `admin` / `admin` login and immediately set a unique password. Do not put credentials in the repository. Confirm that the SQLite data source health check passes and all three provisioned dashboards render.

## SSH tunnel from the main Debian computer

On the Debian workstation, open:

```sh
ssh -N -L 3000:127.0.0.1:3000 dva
```

Then browse to `http://127.0.0.1:3000` on the workstation and authenticate. The tunnel uses existing SSH access; no public Grafana port or firewall change is required. Stop the tunnel with Ctrl-C.

Grafana table panels provide CSV download from the panel menu. Dashboard timezone is `Europe/Sarajevo`; source and acquisition UTC fields retain their explicit UTC suffix.

## Operational verification to record after install

1. Capture `systemctl --user list-timers` and analytics service journal for `cfi-aqm`; verify two successful sync executions separated by five minutes.
2. Compare counts and sample values in the dashboard with read-only SQL against the source DB as `cfi-aqm`; do not give the Grafana account access to the source.
3. Stop only `grafana-server`, verify the collector timer still advances, then start Grafana again.
4. Confirm the dashboard exposes Borik, Centar and Paprikovac and the data-source health panel shows a new sync time.
5. Confirm CSV export and the SSH tunnel from the Debian workstation.
6. Record before/after acquisition and RAW counts plus hash-check result. Do not remove the original database or archive.

## Limits

The analytics status reflects the last successful snapshot. It cannot report a failed synchronization inside its own not-yet-published snapshot; check the systemd journal for that case. Source timestamp freshness is reported as unknown for ambiguous/nonexistent DST times. Wind units/direction, temperature and humidity units remain unverified. Current values reflect the upstream endpoint's `current` label and must not be interpreted as a precise five-minute sensor sample. No conclusion that Eko toplane caused a measured concentration is encoded.
