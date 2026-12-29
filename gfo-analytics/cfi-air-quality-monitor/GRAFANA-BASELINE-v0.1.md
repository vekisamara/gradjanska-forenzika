# CFI AQM Grafana baseline v0.1

**State:** FIX02 implementation staged; owner reports Grafana 13.4.1 and plugin 4.1.3 active. The new snapshot pipeline is not deployed pending approval.

## Architecture

- Official Grafana OSS Debian package, bound to `127.0.0.1`; anonymous access disabled.
- The collector keeps exclusive ownership of its source SQLite database and RAW archive.
- A `cfi-aqm` user timer runs a controlled source snapshot producer and then a separate transformation service every five minutes. SQLite Backup API produces a standalone, DELETE-journal staging snapshot; the transformation service reads it and atomically publishes a sanitized analytics SQLite file.
- The snapshot producer opens the original in `mode=ro`. Its systemd unit retains filesystem/home protections and has a narrow data-directory write exception, matching the existing collector's writable data scope, so SQLite can coordinate WAL `-shm`. The original journal mode is not changed.
- Grafana's OS account can read only that analytics file through a separate `grafana` group. It cannot traverse the collector's private home or read its source DB/RAW archive.
- A systemd drop-in sets `GF_SERVER_HTTP_ADDR=127.0.0.1` before APT can auto-start Grafana; the installer checks all Grafana listeners after package install and restart.
- The SQLite plugin is locked to v4.1.3 in `grafana/plugins.lock`; installation verifies the plugin manifest version.
- SQLite datasource is provisioned with `query_only(1)`, and plugin attach is explicitly disabled.
- Original timestamp labels and payload digests remain available for lineage. A local timestamp receives a UTC value only when it has one unambiguous `Europe/Sarajevo` interpretation.

## Dashboard scope

1. **Air Quality Overview** — current values for the selected stations and an acquisition-time chart for PM2.5, PM10, NO2, SO2 and O3. Each chart point is an endpoint snapshot; source timestamps remain visible and repeated readings are not silently deduplicated.
2. **Borik / Eko toplane** — Borik values plus a comparison view across all three stations. Wind, temperature and humidity are shown as source fields with units left blank where unverified. No wind rose or source-attribution claim is made.
3. **Data Integrity & Monitoring** — endpoint successes/failures, latest successful poll, measurement-time age where unambiguous, repeated links, revision/period coverage, RAW blob count and integrity errors, and disk capacity.

The source only exposes `current`, `previous_hour` and `previous_day` samples in the observed contract. Polling every five minutes does not establish that every point is a new five-minute measurement. The dashboard labels endpoint snapshots and reports observed coverage rather than claiming completeness against an undocumented schedule.

## Acceptance checks

- Automated suite: 30 tests pass in the prepared checkout; includes read-only WAL failure reproduction, backup with absent sidecars, concurrent writes, staging independence, failed atomic publish preservation, analytics mapping, private-column omission, archive race handling, loopback/version guardrails, and DST handling.
- JSON files parse and the admin shell script passes `bash -n`.
- Still pending host verification: the FIX02 snapshot pipeline, live station values, two complete pipeline timer runs, SSH tunnel from the Debian workstation, CSV export, and filesystem isolation under the installed Grafana UID.

See [GRAFANA-DEPLOYMENT-v0.1.md](GRAFANA-DEPLOYMENT-v0.1.md) for installation and access instructions.
