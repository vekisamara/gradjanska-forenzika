# CFI AQM Grafana deployment v0.1

## Preflight record

The earlier read-only preflight on 2026-12-29 found approximately 187 GiB free on `/home` and 13 GiB available RAM; existing CFI Docker services were active. The owner reports Grafana 13.4.1, SQLite plugin 4.1.3, an operational FIX02 snapshot/analytics pipeline, and functional acceptance 6/6 PASS. FIX03 updates the dashboard query model, datasource URI, Grafana plugin settings and listener-profile support. No FIX03 host deployment has been performed. No collector service, source database, RAW file, firewall rule, SSH setting or network setting is changed by this plan.


## FIX03 dashboard/config upgrade

For a clean installation, use `grafana-admin-install.sh` below with the desired profile. The dedicated FIX03 updater is for the already-installed FIX02 runtime. It updates only Grafana provisioning, Grafana INI settings, and the Grafana bind drop-in; it does not reinstall the SQLite plugin or alter the collector, analytics timer, source DB, RAW archive, or staging snapshot. A root-only recovery copy of each preexisting Grafana config/provisioning path is created once so `grafana-admin-fix03-rollback.sh` can restore it.

Default, private access profile:

```sh
sudo bash gfo-analytics/cfi-air-quality-monitor/deploy/grafana-admin-fix03-deploy.sh \
  "$PWD/gfo-analytics/cfi-air-quality-monitor" LOOPBACK
```

Explicit LAN profile (only after the administrator chooses and verifies the host's local IPv4 address):

```sh
sudo bash gfo-analytics/cfi-air-quality-monitor/deploy/grafana-admin-fix03-deploy.sh \
  "$PWD/gfo-analytics/cfi-air-quality-monitor" LAN 192.168.101.136
```

The example address is supplied by the owner for host `dva`; it is not embedded in the reusable baseline or scripts. The updater validates it against `ip -j -4 addr show`, binds Grafana only to that address, preserves authentication and disables anonymous access. It never modifies firewall rules. For LAN mode, the owner must restrict the existing firewall to trusted LAN clients and configure a DHCP reservation (or otherwise guarantee the address remains assigned). Grafana serves HTTP, so credentials and dashboard data are not encrypted on the LAN; use TLS before broader or untrusted-network access. No public listener is configured.

The datasource path is exactly `file:/var/lib/cfi-aqm-analytics/analytics.sqlite3?mode=ro&_pragma=query_only(1)`. Dashboard targets use the plugin's `rawQueryText`, `queryText`, `queryType`, and `timeColumns` model. Time-series panels compare Unix epoch seconds and select an epoch `time` column; source measurement timestamps stay alongside acquisition time. Station selection is interpolated with `${station:sqlstring}`. The integrity dashboard now defines its own station variable.

Plugin auto-preinstallation of Grafana's suggested plugins is disabled with the Grafana 13 `[plugins] preinstall_disabled = true` setting. The already-installed SQLite plugin remains pinned at 4.1.3; the updater does not remove or reinstall it.

For authenticated live API tests, enter credentials interactively (do not place them on a command line or in the repo):

```sh
read -r -p 'Grafana username: ' CFI_GRAFANA_USER
read -r -s -p 'Grafana password: ' CFI_GRAFANA_PASSWORD; echo
export CFI_GRAFANA_USER CFI_GRAFANA_PASSWORD
export CFI_GRAFANA_URL=http://127.0.0.1:3000
python3 gfo-analytics/cfi-air-quality-monitor/tests/grafana_api_smoke.py
unset CFI_GRAFANA_USER CFI_GRAFANA_PASSWORD CFI_GRAFANA_URL
```

Set `CFI_GRAFANA_URL` to the explicitly configured LAN address only when running from an authorized LAN host. The script queries all nine panels and station selection variants through `/api/ds/query`, checks returned frame types and confirms a write query is rejected. The unauthenticated health endpoint was reachable at the owner-reported LAN URL; the datasource API correctly required authentication. No credentials were available to this deployment preparation, so authenticated production API execution remains pending.

Restore the pre-FIX03 Grafana configuration and dashboards with:

```sh
sudo bash gfo-analytics/cfi-air-quality-monitor/deploy/grafana-admin-fix03-rollback.sh
```

This restores the captured Grafana INI, listener drop-in, datasource provisioning and dashboard provisioning, then restarts only Grafana. It does not touch analytics, collector services, source DB, RAW archive, staging or firewall.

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

The script installs Grafana OSS from Grafana Labs' signed stable APT repository, installs the locked `frser-sqlite-datasource` **4.1.3**, provisions dashboards/data source, and starts only the new analytics pipeline timer and `grafana-server`. Plugin version and download URL are recorded in `grafana/plugins.lock`; the installer checks the installed plugin manifest. Grafana suggested plugin preinstallation is disabled with `[plugins] preinstall_disabled = true`; the pinned SQLite plugin is installed explicitly. Grafana 13 CLI is invoked as `grafana cli` with explicit homepath, config and plugin paths. It does not grant sudo to `cfi-aqm` or alter group memberships. Before installing Grafana, the installer writes and loads a systemd drop-in setting `GF_SERVER_HTTP_ADDR` to the validated profile address, so the package's automatic post-install start inherits that bind. The default `LOOPBACK` profile requires every listener to match `127.0.0.1`; an explicitly requested `LAN` profile requires the chosen non-loopback IPv4 address to be assigned to a local interface. Wildcard listeners are rejected. It checks listeners again after package installation and after final restart; failure stops only Grafana.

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
