# CFI AQM Grafana baseline v0.1

**State:** FIX02 pipeline is runtime-validated by the owner. FIX03 dashboard, datasource URI, profile and provisioning corrections are prepared for deployment; no FIX03 host changes have been made by this work.

## Architecture

- Official Grafana OSS Debian package. `LOOPBACK` (127.0.0.1) is the default bind profile. `LAN` accepts only an explicit non-loopback IPv4 address currently assigned to a local interface. Anonymous access remains disabled.
- The collector keeps exclusive ownership of its source SQLite database and RAW archive.
- A `cfi-aqm` user timer runs a controlled source snapshot producer and then a separate transformation service every five minutes. SQLite Backup API produces a standalone, DELETE-journal staging snapshot; the transformation service reads it and atomically publishes a sanitized analytics SQLite file.
- The snapshot producer opens the original in `mode=ro`. Its systemd unit retains filesystem/home protections and has a narrow data-directory write exception, matching the existing collector's writable data scope, so SQLite can coordinate WAL `-shm`. The original journal mode is not changed.
- Grafana's OS account can read only that analytics file through a separate `grafana` group. It cannot traverse the collector's private home or read its source DB/RAW archive.
- A systemd drop-in sets `GF_SERVER_HTTP_ADDR` to the validated profile before APT can auto-start Grafana; the installer checks all Grafana listeners after package install and restart.
- The SQLite plugin is locked to v4.1.3 in `grafana/plugins.lock`; installation verifies the plugin manifest version.
- SQLite datasource uses `file:/var/lib/cfi-aqm-analytics/analytics.sqlite3?mode=ro&_pragma=query_only(1)`. Filesystem permissions, plugin query-only and attach restrictions remain enabled.
- Grafana automatic preinstallation of suggested plugins is disabled; the existing `frser-sqlite-datasource` 4.1.3 remains installed and pinned.
- Original timestamp labels and payload digests remain available for lineage. A local timestamp receives a UTC value only when it has one unambiguous `Europe/Sarajevo` interpretation.

## Dashboard scope

1. **Air Quality Overview** — current values for the selected stations and an acquisition-time chart for PM2.5, PM10, NO2, SO2 and O3. Each chart point is an endpoint snapshot; source timestamps remain visible and repeated readings are not silently deduplicated.
2. **Borik / Eko toplane** — Borik values plus a comparison view across all three stations. Wind, temperature and humidity are shown as source fields with units left blank where unverified. No wind rose or source-attribution claim is made.
3. **Data Integrity & Monitoring** — endpoint successes/failures, latest successful poll, measurement-time age where unambiguous, repeated links, revision/period coverage, RAW blob count and integrity errors, and disk capacity.

The source only exposes `current`, `previous_hour` and `previous_day` samples in the observed contract. Polling every five minutes does not establish that every point is a new five-minute measurement. The dashboard labels endpoint snapshots and reports observed coverage rather than claiming completeness against an undocumented schedule.

## Acceptance checks

- Automated suite: 35 tests pass, including all nine dashboard SQL queries across single/multiple/All station selections, Unix epoch ranges, read-only and atomic replacement checks, and LOOPBACK/LAN address validation.
- `tests/grafana_api_smoke.py` covers the authenticated Grafana datasource API and read rejection. It requires temporary credentials; API health was reachable on the reported host, while datasource API returned 401 without credentials.
- Owner reports runtime acceptance 6/6 PASS for FIX02 and Grafana 13.4.1/plugin 4.1.3. FIX03 API execution and post-deployment dashboard checks remain pending.
- LAN mode does not edit firewall rules; the owner must restrict access to the trusted LAN and reserve the selected address in DHCP. Plain HTTP is not encrypted; use TLS before broader network exposure.

See [GRAFANA-DEPLOYMENT-v0.1.md](GRAFANA-DEPLOYMENT-v0.1.md) for installation and access instructions.
