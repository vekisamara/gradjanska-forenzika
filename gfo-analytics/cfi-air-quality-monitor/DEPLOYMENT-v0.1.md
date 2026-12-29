# CFI-AQM P0 deployment and operations

This release uses Python's standard library, SQLite, and user-level systemd units. The collector makes one HTTPS request per invocation. Runtime data remains in a private directory outside the repository.

## Repository and install paths

The checkout is `~/.local/lib/cfi-aqm` (repository root). The project package is nested at `~/.local/lib/cfi-aqm/gfo-analytics/cfi-air-quality-monitor`; the virtual environment is at the checkout root. Persistent data is `~/.local/share/cfi-aqm`.

```sh
git clone --branch dev/cfi-aqm-001 --single-branch https://github.com/vekisamara/gradjanska-forenzika.git ~/.local/lib/cfi-aqm
python3 -m venv ~/.local/lib/cfi-aqm/.venv
mkdir -p ~/.config/systemd/user ~/.local/share/cfi-aqm
AQM_PROJECT="$HOME/.local/lib/cfi-aqm/gfo-analytics/cfi-air-quality-monitor"
install -m 0644 "$AQM_PROJECT/deploy/cfi-aqm-collect.service" ~/.config/systemd/user/
install -m 0644 "$AQM_PROJECT/deploy/cfi-aqm-collect.timer" ~/.config/systemd/user/
install -m 0644 "$AQM_PROJECT/deploy/cfi-aqm-daily.service" ~/.config/systemd/user/
install -m 0644 "$AQM_PROJECT/deploy/cfi-aqm-daily.timer" ~/.config/systemd/user/
systemctl --user daemon-reload
~/.local/lib/cfi-aqm/.venv/bin/python "$AQM_PROJECT/src/cfi_aqm.py" --data ~/.local/share/cfi-aqm collect
systemctl --user enable --now cfi-aqm-collect.timer cfi-aqm-daily.timer
```

Both service units use the same checkout, venv, and data paths shown above. The collection interval is five minutes. systemd prevents concurrent starts of the same oneshot unit; the collector also takes a nonblocking file lock to prevent manual/timer overlap.

User timers normally require a live user manager. For unattended operation after logout and reboot, the host administrator must enable lingering for the dedicated service account. This changes login-manager behavior only for that account. Do not enable lingering for a shared personal/development account. Example after the dedicated account exists and is approved:

```sh
sudo loginctl enable-linger ACCOUNT
loginctl show-user ACCOUNT -p Linger
```

The result must be `Linger=yes`. No password or administrator credentials belong in this repository or report. No firewall, network, power/sleep, or unrelated system service is changed by these units.

## Migrate an existing user install to the dedicated account

Run these commands in an administrator shell only after the service account exists and reports `Linger=yes`. Set `OLD_ACCOUNT` to the account currently running CFI-AQM. The sequence stops only the old CFI-AQM timers, keeps the old data tree intact, creates a fresh checkout for the service account, copies the SQLite/RAW/manifest data with ownership set to that account, installs user units, and starts the new timers. It does not add sudo rights to the service account or alter sudoers.

```sh
ACCOUNT=cfi-aqm
OLD_ACCOUNT=OLD_ACCOUNT_NAME
TARGET_HOME="$(getent passwd "$ACCOUNT" | cut -d: -f6)"
OLD_HOME="$(getent passwd "$OLD_ACCOUNT" | cut -d: -f6)"
OLD_UID="$(id -u "$OLD_ACCOUNT")"
ACCOUNT_UID="$(id -u "$ACCOUNT")"

sudo -u "$OLD_ACCOUNT" env HOME="$OLD_HOME" XDG_RUNTIME_DIR="/run/user/$OLD_UID" DBUS_SESSION_BUS_ADDRESS="unix:path=/run/user/$OLD_UID/bus" systemctl --user disable --now cfi-aqm-collect.timer cfi-aqm-daily.timer
sudo -u "$OLD_ACCOUNT" env HOME="$OLD_HOME" XDG_RUNTIME_DIR="/run/user/$OLD_UID" DBUS_SESSION_BUS_ADDRESS="unix:path=/run/user/$OLD_UID/bus" systemctl --user stop cfi-aqm-collect.service cfi-aqm-daily.service
sudo install -d -o "$ACCOUNT" -g "$ACCOUNT" -m 0700 "$TARGET_HOME/.local/lib" "$TARGET_HOME/.local/share/cfi-aqm" "$TARGET_HOME/.config/systemd/user"
sudo -u "$ACCOUNT" env HOME="$TARGET_HOME" git clone --branch dev/cfi-aqm-001 --single-branch https://github.com/vekisamara/gradjanska-forenzika.git "$TARGET_HOME/.local/lib/cfi-aqm"
sudo -u "$ACCOUNT" env HOME="$TARGET_HOME" python3 -m venv "$TARGET_HOME/.local/lib/cfi-aqm/.venv"
sudo rsync -a --checksum --chown="$ACCOUNT:$ACCOUNT" "$OLD_HOME/.local/share/cfi-aqm/" "$TARGET_HOME/.local/share/cfi-aqm/"
sudo install -o "$ACCOUNT" -g "$ACCOUNT" -m 0644 "$TARGET_HOME/.local/lib/cfi-aqm/gfo-analytics/cfi-air-quality-monitor/deploy/cfi-aqm-collect.service" "$TARGET_HOME/.config/systemd/user/"
sudo install -o "$ACCOUNT" -g "$ACCOUNT" -m 0644 "$TARGET_HOME/.local/lib/cfi-aqm/gfo-analytics/cfi-air-quality-monitor/deploy/cfi-aqm-collect.timer" "$TARGET_HOME/.config/systemd/user/"
sudo install -o "$ACCOUNT" -g "$ACCOUNT" -m 0644 "$TARGET_HOME/.local/lib/cfi-aqm/gfo-analytics/cfi-air-quality-monitor/deploy/cfi-aqm-daily.service" "$TARGET_HOME/.config/systemd/user/"
sudo install -o "$ACCOUNT" -g "$ACCOUNT" -m 0644 "$TARGET_HOME/.local/lib/cfi-aqm/gfo-analytics/cfi-air-quality-monitor/deploy/cfi-aqm-daily.timer" "$TARGET_HOME/.config/systemd/user/"
sudo python3 "$TARGET_HOME/.local/lib/cfi-aqm/gfo-analytics/cfi-air-quality-monitor/deploy/verify_migration.py" --source "$OLD_HOME/.local/share/cfi-aqm" --target "$TARGET_HOME/.local/share/cfi-aqm"
sudo -u "$ACCOUNT" env HOME="$TARGET_HOME" XDG_RUNTIME_DIR="/run/user/$ACCOUNT_UID" DBUS_SESSION_BUS_ADDRESS="unix:path=/run/user/$ACCOUNT_UID/bus" systemctl --user daemon-reload
sudo -u "$ACCOUNT" env HOME="$TARGET_HOME" XDG_RUNTIME_DIR="/run/user/$ACCOUNT_UID" DBUS_SESSION_BUS_ADDRESS="unix:path=/run/user/$ACCOUNT_UID/bus" "$TARGET_HOME/.local/lib/cfi-aqm/.venv/bin/python" "$TARGET_HOME/.local/lib/cfi-aqm/gfo-analytics/cfi-air-quality-monitor/src/cfi_aqm.py" --data "$TARGET_HOME/.local/share/cfi-aqm" verify
sudo -u "$ACCOUNT" env HOME="$TARGET_HOME" XDG_RUNTIME_DIR="/run/user/$ACCOUNT_UID" DBUS_SESSION_BUS_ADDRESS="unix:path=/run/user/$ACCOUNT_UID/bus" systemctl --user enable --now cfi-aqm-collect.timer cfi-aqm-daily.timer
sudo -u "$ACCOUNT" env HOME="$TARGET_HOME" XDG_RUNTIME_DIR="/run/user/$ACCOUNT_UID" DBUS_SESSION_BUS_ADDRESS="unix:path=/run/user/$ACCOUNT_UID/bus" systemctl --user start cfi-aqm-collect.service
```

Keep the old data directory and the pre-migration backup until the copied database counts and complete RAW verifier match. To roll back, stop only the new account's two timers and re-enable the old account's two timers; do not delete either data tree.

To test lingering without a login session, let the administrator command session exit, wait at least 5 minutes, check that `loginctl list-sessions` shows no session for the service account, then query that account's `LastTriggerUSec` and collector status using its user bus. A new successful acquisition timestamp after the no-session interval proves the timer fired while no service-account login session existed.

After migration, the administrator can run the automated six-minute proof (it ignores the persistent `manager` session and fails if it sees an interactive login):

```sh
sudo bash "$(getent passwd cfi-aqm | cut -d: -f6)/.local/lib/cfi-aqm/gfo-analytics/cfi-air-quality-monitor/deploy/verify_sessionless.sh" cfi-aqm
```

The script requires the timer's last trigger to advance and a successful acquisition to complete after the observation interval begins. It only reads status and does not change timer settings.

## Status, integrity and coverage

```sh
systemctl --user status cfi-aqm-collect.timer cfi-aqm-daily.timer
systemctl --user list-timers --all
journalctl --user -u cfi-aqm-collect.service -u cfi-aqm-daily.service --since today
~/.local/lib/cfi-aqm/.venv/bin/python ~/.local/lib/cfi-aqm/gfo-analytics/cfi-air-quality-monitor/src/cfi_aqm.py --data ~/.local/share/cfi-aqm status
~/.local/lib/cfi-aqm/.venv/bin/python ~/.local/lib/cfi-aqm/gfo-analytics/cfi-air-quality-monitor/src/cfi_aqm.py --data ~/.local/share/cfi-aqm verify
~/.local/lib/cfi-aqm/.venv/bin/python ~/.local/lib/cfi-aqm/gfo-analytics/cfi-air-quality-monitor/src/cfi_aqm.py --data ~/.local/share/cfi-aqm coverage
```

Status warns when free disk is below 1 GiB or 5%, latest successful acquisition is over 15 minutes old, a current source measurement is over 15 minutes old, or the latest acquisition failed/was rate limited. The 429 handler honours `Retry-After`; if missing or invalid it defers requests for five minutes. Deferred attempts are recorded and visible. No aggressive retries or retry storm are used.

RAW writes use a same-directory temporary file, complete-write loop, file `fsync`, atomic no-overwrite publication, and directory `fsync`. Failed writes clean their temporary file; a final content-addressed filename never denotes a partially written response. `verify` checks every JSON blob in the full RAW tree, the hash encoded in its path, all database references, and missing, modified, or unreferenced files.

The daily timer runs at 00:15 UTC and writes a manifest for the previous, closed UTC day. `manifests/YYYY-MM-DD.json` contains every acquisition attempt for that UTC day and a SHA-256 inventory of the complete RAW archive. The corresponding `reports/coverage_YYYY-MM-DD.json` contains per-station/per-period revisions and acquisition links observed that day, distinct source timestamps, and first/last raw source timestamps. A manually generated current-day report is marked `in_progress`; the next daily run finalizes it. Daily service runs the manifest, archive verifier, and status commands; results go to the user journal.

## Data and source limitations

Source timestamps remain raw strings because the endpoint does not provide an explicit UTC offset. Ambiguous/nonexistent local times are not converted to invented UTC timestamps. Repeated identical values remain separate acquisition events linked to one normalized revision. Unknown units remain null. The municipal source's redistribution licence is unverified, so keep runtime data private. This project measures archive integrity, not institutional authenticity or measurement accuracy.

## Rollback

```sh
systemctl --user disable --now cfi-aqm-collect.timer cfi-aqm-daily.timer
systemctl --user stop cfi-aqm-collect.service cfi-aqm-daily.service
```

Keep `~/.local/share/cfi-aqm` (RAW archive, SQLite, manifests, coverage reports, and logs) for evidence retention. Remove only project code and unit files if desired. Do not delete data as part of rollback. Confirm unrelated services remain active.

## Follow-up

Start the follow-up clock at the first verified timer acquisition under the dedicated account while it has no interactive login session. At +24 hours and +7 days, run:

```sh
~/.local/lib/cfi-aqm/.venv/bin/python ~/.local/lib/cfi-aqm/gfo-analytics/cfi-air-quality-monitor/src/cfi_aqm.py --data ~/.local/share/cfi-aqm status
~/.local/lib/cfi-aqm/.venv/bin/python ~/.local/lib/cfi-aqm/gfo-analytics/cfi-air-quality-monitor/src/cfi_aqm.py --data ~/.local/share/cfi-aqm verify
~/.local/lib/cfi-aqm/.venv/bin/python ~/.local/lib/cfi-aqm/gfo-analytics/cfi-air-quality-monitor/src/cfi_aqm.py --data ~/.local/share/cfi-aqm coverage
systemctl --user list-timers --all
journalctl --user -u cfi-aqm-collect.service --since '24 hours ago'
```

Record the interval in UTC, successful/failed attempts, timer gaps, full RAW verifier result, daily manifest hashes for every completed UTC date, station/period acquisition links, distinct source timestamps, stale warnings and disk free space. Five-minute cadence yields 288 expected triggers per complete day (2016 per seven complete days); compare actual runs with those expectations and note migration/maintenance downtime. These reviews remain NOT TESTED until the periods have elapsed. No additional sources, PostgreSQL, or Grafana are part of P0.
