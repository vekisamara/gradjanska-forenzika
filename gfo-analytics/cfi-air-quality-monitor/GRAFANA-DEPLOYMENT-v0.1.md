# CFI AQM Grafana deployment v0.1

## Preflight record

The earlier read-only preflight on 2026-12-29 found approximately 187 GiB free on `/home` and 13 GiB available RAM; existing CFI Docker services were active. The current observed runtime supplied by the owner reports Grafana 13.4.1 and SQLite plugin 4.1.3 active, with the analytics timer enabled and its service failing on WAL snapshot. FIX02 therefore uses the narrow updater below; the full installation instructions remain for a fresh host. No collector service, source database, RAW file, firewall rule, SSH setting or network setting is changed by this plan.

## Install on the HP laptop

Make an isolated deployment checkout on the HP laptop (do not reuse the collector's working tree):

```sh
git clone --single-branch --branch dev/cfi-aqm-grafana-001 \
  https://github.com/vekisamara/gradjanska-forenzika.git /tmp/cfi-aqm-grafana-deploy
cd /tmp/cfi-aqm-grafana-deploy
```

Before installation, first capture the existing collector state and run this strictly read-only source/archive check as `cfi-aqm`:

```sh
df -h /home
free -h
SERVICE_UID="$(id -u cfi-aqm)"
sudo -u cfi-aqm env "XDG_RUNTIME_DIR=/run/user/$SERVICE_UID" \
  "DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/$SERVICE_UID/bus" \
  systemctl --user list-timers --all
sudo -u cfi-aqm /usr/bin/python3 "$PWD/gfo-analytics/cfi-air-quality-monitor/deploy/preflight_readonly.py" --data /home/cfi-aqm/.local/share/cfi-aqm
```

The preflight prints aggregate counts, integrity status and free space only. It opens SQLite with `mode=ro`, never changes the journal mode, and hashes the RAW archive without publishing its content. WAL-mode SQLite may temporarily create its coordination `-shm` sidecar in the account-owned data directory; it does not write database pages or change journal mode. Stop and investigate if `ok` is false. If `raw_pending_unreferenced` is nonzero, leave the collector running and repeat the preflight after 10 minutes; proceed when `ok` is true and that pending count is zero. Retain the output privately until sanitized. The current FIX02 update can be deployed only after owner approval and does not require a fresh Grafana package installation.

## FIX02 update for the already-installed host

The observed host already has Grafana 13.4.1 and SQLite plugin 4.1.3. After owner approval, use this narrowly scoped updater instead of rerunning the full package installer:

```sh
sudo bash gfo-analytics/cfi-air-quality-monitor/deploy/grafana-admin-fix02-deploy.sh \
  "$PWD/gfo-analytics/cfi-air-quality-monitor"
```

It only installs the source snapshot script and four `cfi-aqm` user units, creates the private staging directory, reloads/restarts the P1 analytics timer, and starts one pipeline run. It does not invoke APT or Grafana CLI and does not restart Grafana or any collector unit. It will return a nonzero status if the cfi-aqm user bus is unavailable or snapshot/analytics service fails.

When preflight is `ok`, run the installer as the computer administrator:

```sh
sudo bash gfo-analytics/cfi-air-quality-monitor/deploy/grafana-admin-install.sh \
  "$PWD/gfo-analytics/cfi-air-quality-monitor"
```

The script installs Grafana OSS from Grafana Labs' signed stable APT repository, installs the locked `frser-sqlite-datasource` **4.1.3**, provisions dashboards/data source, and starts only the new analytics pipeline timer and `grafana-server`. Plugin version and download URL are recorded in `grafana/plugins.lock`; the installer checks the installed plugin manifest. Grafana 13 CLI is invoked as `grafana cli` with explicit homepath, config and plugin paths. It does not grant sudo to `cfi-aqm` or alter group memberships. Before installing Grafana, the installer writes and loads a systemd drop-in setting `GF_SERVER_HTTP_ADDR=127.0.0.1`, so the package's automatic post-install start inherits the loopback bind. If any existing Grafana process is not verified loopback-only, or its active service has no verifiable listener, the installer exits before making changes. It checks listeners again after package installation and after final restart; failure stops only Grafana.

The existing P1 analytics timer name remains enabled. Its target is updated to a sandboxed pipeline that starts, in order, `cfi-aqm-snapshot.service` and then the unchanged read-only analytics transformation service. The snapshot producer opens the original DB with SQLite `mode=ro` and uses the SQLite Backup API into `/var/lib/cfi-aqm-staging`. Its unit keeps `ProtectSystem=strict` and `ProtectHome=read-only`, with a narrow writable exception to the same collector-owned data directory already writable by the collector, because SQLite must coordinate/create `aqm.sqlite3-shm` for read-only WAL access. It never changes source journal mode. The destination is normalized to DELETE journal mode and integrity-checked before atomic publication. The staging directory is `0700` for `cfi-aqm`; Grafana cannot read it. Analytics transformation has read-only access to the staging snapshot and RAW input and write access only to the separate analytics output.

Review the script and verify these conditions after it finishes:

```sh
sudo systemctl --no-pager --full status grafana-server
sudo ss -ltnp | grep '127.0.0.1:3000'
sudo -u grafana test ! -r /home/cfi-aqm/.local/share/cfi-aqm/aqm.sqlite3
sudo -u grafana test ! -r /home/cfi-aqm/.local/share/cfi-aqm/raw
sudo -u grafana test ! -r /var/lib/cfi-aqm-staging/collector-snapshot.sqlite3
sudo -u grafana test -r /var/lib/cfi-aqm-analytics/analytics.sqlite3
SERVICE_UID="$(id -u cfi-aqm)"
sudo -u cfi-aqm env "XDG_RUNTIME_DIR=/run/user/$SERVICE_UID" \
  "DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/$SERVICE_UID/bus" \
  systemctl --user list-timers --all
sudo -u cfi-aqm env "XDG_RUNTIME_DIR=/run/user/$SERVICE_UID" \
  "DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/$SERVICE_UID/bus" \
  systemctl --user status cfi-aqm-analytics-sync.timer cfi-aqm-analytics-sync.service --no-pager
```

The UID and bus path are derived dynamically. The existing collector account has no sudo rights; these commands run as administrator only where explicitly prefixed with `sudo`.

Open Grafana at `http://127.0.0.1:3000`. On first login, use the package's initial `admin` / `admin` login and immediately set a unique password. Do not put credentials in the repository. Confirm that the SQLite data source health check passes and all three provisioned dashboards render.

## SSH tunnel from the main Debian computer

On the Debian workstation, open:

```sh
ssh -N -L 3000:127.0.0.1:3000 dva
```

Then browse to `http://127.0.0.1:3000` on the workstation and authenticate. The tunnel uses existing SSH access; no public Grafana port or firewall change is required. Stop the tunnel with Ctrl-C.

Grafana table panels provide CSV download from the panel menu. Dashboard timezone is `Europe/Sarajevo`; source and acquisition UTC fields retain their explicit UTC suffix.

## Operational verification to record after install

1. Capture `systemctl --user list-timers` and journals for snapshot, pipeline, and analytics sync under `cfi-aqm`; verify two successful complete pipelines separated by five minutes.
2. Compare counts and sample values in the dashboard with read-only SQL against the source DB as `cfi-aqm`; do not give the Grafana account access to the source.
3. Stop only `grafana-server`, verify the collector timer still advances, then start Grafana again.
4. Confirm the dashboard exposes Borik, Centar and Paprikovac and the data-source health panel shows a new sync time.
5. Confirm CSV export and the SSH tunnel from the Debian workstation.
6. Record before/after acquisition and RAW counts plus hash-check result. Do not remove the original database or archive.

## Limits

The analytics status reflects the last successful transformation. It cannot report a failed snapshot or synchronization inside its own not-yet-published snapshot; check the respective systemd journal. Source timestamp freshness is reported as unknown for ambiguous/nonexistent DST times. Wind units/direction, temperature and humidity units remain unverified. Current values reflect the upstream endpoint's `current` label and must not be interpreted as a precise five-minute sensor sample. No conclusion that Eko toplane caused a measured concentration is encoded.

## Recovery after a failed snapshot

The pipeline starts the transform only after the snapshot unit succeeds. On snapshot failure, the previous staging snapshot and previous analytics publication remain in place. Inspect and retry only the P1 pipeline; do not edit permissions, switch journal mode, or stop/reset collector services:

```sh
SERVICE_UID="$(id -u cfi-aqm)"
sudo -u cfi-aqm env "XDG_RUNTIME_DIR=/run/user/$SERVICE_UID" \
  "DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/$SERVICE_UID/bus" \
  systemctl --user status cfi-aqm-snapshot.service cfi-aqm-analytics-pipeline.service cfi-aqm-analytics-sync.service --no-pager
sudo -u cfi-aqm env "XDG_RUNTIME_DIR=/run/user/$SERVICE_UID" \
  "DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/$SERVICE_UID/bus" \
  journalctl --user -u cfi-aqm-snapshot.service -u cfi-aqm-analytics-pipeline.service -u cfi-aqm-analytics-sync.service -n 100 --no-pager
sudo -u cfi-aqm env "XDG_RUNTIME_DIR=/run/user/$SERVICE_UID" \
  "DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/$SERVICE_UID/bus" \
  systemctl --user start cfi-aqm-analytics-pipeline.service
```

The manual retry does not stop or reconfigure collection. If it fails again, keep the previous analytics snapshot and investigate the reported staging/source access error before retrying.

## RAW verification race handling

The collector atomically publishes a content-addressed RAW file before committing its acquisition row. A concurrent analytics snapshot can therefore see a brand-new valid RAW blob just before its database reference becomes visible. The synchronizer and preflight hash every visible JSON file and every referenced blob, but classify an unreferenced file younger than 10 minutes as `raw_pending_unreferenced` rather than an integrity failure. A blob still unreferenced after that grace period is an integrity error. No collector lock is acquired, so the five-minute collector is never delayed or skipped by verification. Since RAW blobs are immutable after atomic publication, reading a visible file cannot observe a partial write.

## Rollback

Run the rollback script as administrator to disable and remove only the analytics timer, pipeline/snapshot units, staging snapshot, Grafana provisioning, analytics copy and P1 synchronizer. It leaves the Grafana package stopped and disabled, retains its loopback systemd override, and does not remove collector files or units:

```sh
sudo bash gfo-analytics/cfi-air-quality-monitor/deploy/grafana-admin-rollback.sh
```

For full package removal, use the explicit option. It is refused unless the installer recorded that this P1 deployment installed the Grafana package:

```sh
sudo bash gfo-analytics/cfi-air-quality-monitor/deploy/grafana-admin-rollback.sh --remove-grafana-package
```

The full option also removes only the P1-created APT source/key and loopback override, and restores the pre-install `grafana.ini` or removes the package-created file when none existed before. Both rollback paths stop only `grafana-server` and `cfi-aqm-analytics-sync`; they never stop or disable `cfi-aqm-collect` or `cfi-aqm-daily`, and never reference the source database or RAW directory.
