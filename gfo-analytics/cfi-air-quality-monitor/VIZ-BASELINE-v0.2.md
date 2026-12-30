# CFI-AQM-VIZ-002 Phase 0 baseline audit

**Audit time:** 2026-12-30 (Europe/Belgrade)  
**Repository commit:** `60e6a65472498336e162d78ec335b5f4cf5f37fe`  
**Audit branch:** `dev/cfi-aqm-viz-002`, created from the repository's `dev/cfi-aqm-grafana-001` head.  
**Audit scope:** Repository and read-only runtime observations. No host configuration, Grafana, collector, timer, database, or RAW file was changed.

## Repository state and rollback point

The source worktree was clean at the audit commit. The dashboard provider is file based: `grafana/provisioning/dashboards/cfi-aqm.yaml` points to `/etc/grafana/provisioned-dashboards/cfi-aqm`, populated from the three JSON files under `grafana/dashboards/`. The provisioned datasource UID is `cfi-aqm-sqlite`.

The three deployed-candidate definitions are preserved in Git at the audit commit above. Their pre-change SHA-256 values are:

| Dashboard | SHA-256 |
|---|---|
| `air-quality-overview.json` | `6d61ec06c43f5b0c1d0349aeb1ed7b55d1e3c468ded27186156349a1ca491374` |
| `borik-eko-toplane.json` | `08bbe8eca48f5b2d4d053a3769a6d340f0223cc1012d8c0219ca7754f2fc8094` |
| `data-integrity-monitoring.json` | `9519e582ed60b6c9ef6ddd1279a931614b913f3ac5be4afdcd7b44418f670c88` |

Repository rollback uses a new revert commit. Runtime rollback will use a dedicated administrator script that first preserves the live provisioning/configuration files locally under root-only permissions; it will not touch the evidence DB, RAW archive, staging DB, collection service, or acquisition timer.

## Analytics and source model

`deploy/sync_analytics.py` publishes a separate sanitized SQLite schema with `acquisition`, `sample_revision`, `observation`, `sample_acquisition`, and `monitor_status` tables; it defines no views. It omits source-only event details and RAW paths. The source collector stores the original source time as text and separately stores UTC request/completion and first-seen timestamps. The analytical transform adds `source_time_utc` only when the naive `DD-MM-YYYY HH:MM:SS` label has exactly one valid `Europe/Sarajevo` interpretation; ambiguous, nonexistent, and unparsable labels retain a status and no invented UTC value.

The current source payload exposes three ordered series entries (mapped in this repository to `current`, `previous_hour`, `previous_day`) and 14 positional cells. The live public endpoint returned keys for PM2.5, PM10, NO2, O3 and SO2 in its `values` object during this audit, but that object did not include unit or averaging metadata. It was inspected in memory only and was not written to the repository or evidence store.

The collector code maps PM2.5, PM10, NO2, SO2 and O3 to `µg/m³`; the code and old data contract are not, by themselves, sufficient source evidence for the live endpoint's unit and averaging semantics. The City page publishes regulatory limit values and units, not a field-level contract for the real-time JSON response. Its footnotes distinguish CO's mg/m³ and other standards, which must not be transferred to endpoint values without confirmation. Official historical reports contain averaging-period and measurement-method context for their reports, not a proven mapping to the live endpoint series. Accordingly, the v0.2 visualization must label endpoint units and averaging semantics unconfirmed until direct endpoint metadata or operator confirmation establishes them.

References inspected:

- [City of Banja Luka air-quality information page](https://starisajt.banjaluka.rs.ba/gradjani/podaci-o-kvalitetu-vazduha/)
- [City continuous-measurement report, 29 October 2022](https://starisajt.banjaluka.rs.ba/wp-content/uploads/2022/11/28-31.10.2022..pdf)
- [City announcement on real-time air-quality data](https://starisajt.banjaluka.rs.ba/prvi-put-podaci-o-kvalitetu-vazduha-u-realnom-vremenu/)

## Dashboard defects found in repository definitions

- The overview and Borik comparison lines use acquisition completion as the plotted timestamp, despite also selecting `source_time_raw`. That raw source label is a string dimension in the SQLite plugin's long-to-wide result, so it can split one logical pollutant/station line into a new series on each source timestamp.
- Those panels also join through `sample_acquisition`; a repeated acquisition link can duplicate a source observation in a chart.
- Dashboard station controls are not consistent. The overview current table is filtered, the Borik current table is fixed to Borik (and labelled as Borik), while other integrity queries are unfiltered. The repository state does not prove why the reported screenshot showed Borik with Centar selected; authenticated live panel JSON/query inspection was unavailable.
- The overview panels are not pollutant-specific. There is no distinct latest-observation view with freshness and age, and evidence diagnostics are mixed into the current-value table.
- The three dashboards currently use generic `short` units. The unit contract does not establish real-time endpoint units, period definitions, or compatible threshold comparisons.

## Runtime baseline

- `http://192.168.101.136:3000/api/health` returned HTTP 200, Grafana `13.4.1`, database `ok`.
- `user@1001.service` is active and `cfi-aqm` resolves to UID 1001. This does not establish the status of its user timers.
- The SSH account is `veki`; noninteractive `sudo -u cfi-aqm` is denied because a password is required. It cannot stat the collector DB, RAW archive, staging DB, analytics DB, or cfi-aqm user bus.
- Grafana datasource API access without credentials returned HTTP 401. Dashboard export, datasource health, current plugin manifest, and live panel responses could not be independently inspected.
- Therefore current collector timer state and on-host SHA-256/manifest integrity are **not independently verified in this audit**. The previous owner-reported 6/6 FIX02 acceptance is recorded as owner-supplied history only, not current evidence. No claim of current evidence integrity is made.

## Corrective-review clarification

This report records the read-only baseline before VIZ-002 implementation. Its description of the then-current analytics transform parsing source wall times with `Europe/Sarajevo` is a description of prior code, not confirmation of the feed timezone. FIX01 now treats the feed timezone/DST convention as unconfirmed, leaves `source_time_utc` NULL, and uses explicitly labelled `first_seen_utc` for trend display until a source/operator contract is obtained.

## Phase 0 exit status

Repository audit, schema/source-code inspection, dashboard backup point, and rollback design are complete. Runtime dashboard/API inspection and on-host evidence integrity remain blocked by lack of Grafana credentials and administrator access. Implementation can proceed against the sanitized schema and synthetic fixtures; production deployment must wait for an administrator to run the read-only integrity preflight and supply sanitized runtime/API evidence.
