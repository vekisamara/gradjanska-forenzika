# AQM-MET-003 — Automated LQBK reference trial

Status: deployment candidate only; no system units installed or enabled by development.
Branch: `dev/cfi-aqm-met-003`.

## Accepted AQM-MET-002 evidence

The owner reports one authorized live request on `dva` at `2026-12-31T17:08:56Z`, acquisition `a2234042-cd1f-4a24-b3be-7df0dda88a41`, HTTP 200, four parsed METAR reports, two total archived acquisitions, two RAW blobs, integrity PASS and exit 0. Live access was disabled after the acquisition. The owner reports deployed FIX02 files matched commit `a1597df645042f7958cfbb725a6a949fe594eb34` byte-for-byte. This is owner-reported production acceptance; no independent production check or additional request was made.

## Trial architecture

- System-level `cfi-aqm-metar-collect.service` runs as `cfi-meteo`; `Type=oneshot` and the persistent SQLite request gate serialize runs.
- `cfi-aqm-metar-collect.timer` starts after boot and repeats every 15 minutes. Adapter gate stays at 900 seconds and 96 calls per UTC day; the request is fixed to LQBK and a two-hour history.
- Runner uses `--bounded-trial` and refuses a request if the UTC expiry is absent or reached.
- A separate root-owned persistent calendar expiry timer is rendered with an absolute UTC deadline exactly 24 hours after activation. Its service disables collection and atomically sets `live_enabled=false`. If the host reboots across the deadline, `Persistent=true` delivers the missed expiry and the runner's own deadline guard blocks any early competing start.
- The app and systemd files are root-owned; configuration is root-owned and readable by `cfi-meteo`; only `/var/lib/cfi-aqm-meteo` is writable by the acquisition service. The account is required to retain a non-interactive shell and have no sudo grant. No changes to account groups or privileges are made.
- No existing CFI-AQM collector, timer, analytics/Grafana service, firewall or network configuration is modified.

## Trial summary

`deploy/metar_trial_summary.py` opens evidence and request-gate SQLite databases read-only and emits JSON only. It reports trial-bounded successful and failed acquisition counts (HTTP 200/204 treated as successful source responses), request count, gate daily maximum, unique report and observation-slot counts, additional report revisions, `COR` report count, UTC observation/acquisition coverage, and RAW/database integrity. It does not change either database, manifests or RAW files.

## Validation record

Focused systemd/schedule/expiry/isolation results are in `AQM-MET-003-TEST-RESULTS.md`. Production criteria remain NOT ASSESSED until the owner authorizes the exact pinned payload and the 24-hour trial is observed through expiry.
