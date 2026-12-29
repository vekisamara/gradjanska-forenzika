# CFI AQM Grafana baseline v0.1

**State:** implementation staged; host installation pending the computer owner's privileged execution.

## Architecture

- Official Grafana OSS Debian package, bound to `127.0.0.1`; anonymous access disabled.
- The collector keeps exclusive ownership of its source SQLite database and RAW archive.
- A `cfi-aqm` user timer takes a consistent SQLite backup snapshot every five minutes and publishes a sanitized analytics SQLite file by atomic replacement.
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

- Automated suite: 26 tests pass in the prepared checkout; includes atomic analytics publication, source read-only behavior, private-column omission, lineage retention, archive race handling, loopback/version guardrails, and DST handling.
- JSON files parse and the admin shell script passes `bash -n`.
- Not yet host-verified: package/plugin availability, Grafana service state, live station values, live timer execution, SSH tunnel from the Debian workstation, CSV export, dashboard query execution, or isolation under the installed Grafana UID. These require the owner to run the documented admin step first.

See [GRAFANA-DEPLOYMENT-v0.1.md](GRAFANA-DEPLOYMENT-v0.1.md) for installation and access instructions.
