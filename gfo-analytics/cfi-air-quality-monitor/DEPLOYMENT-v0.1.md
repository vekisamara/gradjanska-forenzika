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

The daily timer writes `manifests/YYYY-MM-DD.json`, containing every acquisition attempt for that UTC day and a SHA-256 inventory of the complete RAW archive. It also writes `reports/coverage_YYYY-MM-DD.json` with per-station/per-period revision counts, distinct source timestamps, first/last raw source timestamps, and acquisition-link counts. Daily service runs the manifest, archive verifier, and status commands; results go to the user journal.

## Data and source limitations

Source timestamps remain raw strings because the endpoint does not provide an explicit UTC offset. Ambiguous/nonexistent local times are not converted to invented UTC timestamps. Repeated identical values remain separate acquisition events linked to one normalized revision. Unknown units remain null. The municipal source's redistribution licence is unverified, so keep runtime data private. This project measures archive integrity, not institutional authenticity or measurement accuracy.

## Rollback

```sh
systemctl --user disable --now cfi-aqm-collect.timer cfi-aqm-daily.timer
systemctl --user stop cfi-aqm-collect.service cfi-aqm-daily.service
```

Keep `~/.local/share/cfi-aqm` (RAW archive, SQLite, manifests, coverage reports, and logs) for evidence retention. Remove only project code and unit files if desired. Do not delete data as part of rollback. Confirm unrelated services remain active.

## Follow-up

Review coverage and source freshness after 24 hours and seven days. These periods cannot be claimed complete at installation time. No additional sources, PostgreSQL, or Grafana are part of P0.
