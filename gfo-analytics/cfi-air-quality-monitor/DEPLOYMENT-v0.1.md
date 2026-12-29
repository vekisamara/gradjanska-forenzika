# CFI-AQM P0 deployment and operations

This release uses Python's standard library, SQLite and a user-level systemd timer. The collector makes one HTTPS request per invocation, archives response bytes locally under a SHA-256 content address before parsing, and records every attempt in SQLite. Runtime data is not part of this repository.

## Install on Debian/Linux

Use a dedicated account and private paths. Copy this project directory to `~/.local/lib/cfi-aqm`, create a virtual environment (no packages are required), then install the user units:

```sh
mkdir -p ~/.local/lib/cfi-aqm ~/.config/systemd/user ~/.local/share/cfi-aqm
cp -a gfo-analytics/cfi-air-quality-monitor/. ~/.local/lib/cfi-aqm/
python3 -m venv ~/.local/lib/cfi-aqm/.venv
install -m 0644 ~/.local/lib/cfi-aqm/deploy/cfi-aqm-collect.service ~/.config/systemd/user/
install -m 0644 ~/.local/lib/cfi-aqm/deploy/cfi-aqm-collect.timer ~/.config/systemd/user/
systemctl --user daemon-reload
~/.local/lib/cfi-aqm/.venv/bin/python ~/.local/lib/cfi-aqm/src/cfi_aqm.py --data ~/.local/share/cfi-aqm collect
systemctl --user enable --now cfi-aqm-collect.timer
```

User timers run only while the user system manager is alive. For unattended collection after logout and reboot, an administrator must enable lingering for the dedicated account (`loginctl enable-linger ACCOUNT`) or install equivalent system units. This project does not change login policy, power/sleep settings, firewall, or system-wide services. No public port is opened.

## Status and verification

```sh
systemctl --user status cfi-aqm-collect.timer cfi-aqm-collect.service
systemctl --user list-timers cfi-aqm-collect.timer
journalctl --user -u cfi-aqm-collect.service --since today
~/.local/lib/cfi-aqm/.venv/bin/python ~/.local/lib/cfi-aqm/src/cfi_aqm.py --data ~/.local/share/cfi-aqm status
~/.local/lib/cfi-aqm/.venv/bin/python ~/.local/lib/cfi-aqm/src/cfi_aqm.py --data ~/.local/share/cfi-aqm verify
~/.local/lib/cfi-aqm/.venv/bin/python ~/.local/lib/cfi-aqm/src/cfi_aqm.py --data ~/.local/share/cfi-aqm export ~/.local/share/cfi-aqm/export.csv
```

SQLite is the acquisition ledger. `raw/` contains immutable response blobs; verify reports each distinct referenced blob. `acquisition` contains attempts, including errors and repeated identical responses. `sample_revision` preserves changed source content as a new revision. Source timestamps remain raw strings because the endpoint does not provide an explicit UTC offset; do not treat request time as measurement time. Status reports stale current source timestamps separately from successful retrieval time. Unknown units remain null. The city source's redistribution licence is unverified, so keep runtime data private.

## Rollback

```sh
systemctl --user disable --now cfi-aqm-collect.timer
systemctl --user stop cfi-aqm-collect.service
```

Keep `~/.local/share/cfi-aqm` (RAW blobs, SQLite and exports) for evidence retention. Remove only the project code and the two unit files if desired. Do not delete data as part of rollback. Confirm unrelated user services remain active.

## Known P0 limitations

- The observed source has three stations and three 14-cell periods; field units other than the five labelled in the public page's JS view remain unverified.
- The endpoint is an observed public web interface, not a formal API or source-quality certification. No claim is made about measurement accuracy or legal compliance.
- Historical sample timestamps are not backfilled. Repeated identical values remain separate acquisition events linked to one normalized revision.
- Check disk capacity and backup the data directory to an owner-approved private destination. No automatic remote backup is configured.
- A 24-hour and seven-day coverage review must be performed later; installation alone cannot establish those results.
