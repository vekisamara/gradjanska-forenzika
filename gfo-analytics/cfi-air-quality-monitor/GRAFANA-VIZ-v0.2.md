# CFI-AQM Grafana visualization v0.2

## Scope and operating boundary

The candidate is built on the sanitized analytics database and the existing three provisioned dashboards. It does not alter collector schema, original SQLite evidence, RAW files, manifests, acquisition timers, or Grafana datasource permissions. Grafana continues to read only `/var/lib/cfi-aqm-analytics/analytics.sqlite3`; it has no datasource path to collector, RAW, or staging storage. All analytical values are re-derived from the sanitized snapshot by `sync_analytics.py`.

The Phase 0 findings and exact Git rollback point are in [VIZ-BASELINE-v0.2.md](VIZ-BASELINE-v0.2.md). That audit did not have credentials or administrator access to verify current on-host timer state, archive integrity, authenticated dashboard responses, or datasource execution. No production install has been performed for this candidate.

## Dashboard behavior

- Overview and Borik dashboards have separate pollutant charts for available fields. Each chart returns `time`, a stable station metric, and numeric `value`; `source_time_raw` is not a time-series dimension.
- Trend time is the source observation time only where it parses to exactly one `Europe/Sarajevo` instant. UTC epoch seconds are queried and Grafana displays `Europe/Sarajevo`.
- Deduplication selects one deterministic latest revision for each station, field, period, and source instant. Repeated acquisition links do not enter trend queries. Full source and acquisition identity remains available in diagnostics.
- The trend SQL inserts a NULL delimiter if two adjacent observations are more than 900 seconds apart. This marks a gap; it does not fill it.
- Dashboard ranges are 1h, 6h, 24h, 7d, 30d, and Grafana's custom picker. Historical tables and trends use the selected bounds. Cards/tables explicitly labelled “ignores dashboard time range” intentionally show current state.
- Station selectors are multi-select with All. The Borik research dashboard retains one explicitly labelled fixed-Borik panel; its other station comparison panels use the selector.
- Station line identity, color and line style are stable: Borik orange solid, Centar blue dashed, Paprikovac green dotted.

## Measurement contract

`deploy/measurement-contract-v0.2.csv` is the reviewable register. It has one entry per station/source field and records source reference, verification date, unit, averaging period, status, and restrictions. Current endpoint evidence did not establish field-level units or averaging periods. All entries are therefore `UNCONFIRMED`, unit and period are blank, and dashboards show raw numbers with an explicit unconfirmed label. No health thresholds, unit conversion, quantitative cross-station difference, or wind rose is enabled. A field is eligible for such use only after an evidence-backed register update marks it `CONFIRMED` and supplies both unit and averaging period.

## Deploy and rollback

The candidate is not yet deployed on `dva`. After owner approval, the narrowly scoped administrator command from the repository root is:

```sh
sudo bash gfo-analytics/cfi-air-quality-monitor/deploy/grafana-admin-viz002-deploy.sh \
  "$PWD/gfo-analytics/cfi-air-quality-monitor"
```

The script saves the previous analytics transform, contract register, and dashboard directory under root-only `/var/lib/cfi-aqm-grafana-viz002`, installs the transform/register and dashboards atomically per file, runs the existing snapshot/analytics pipeline once, and restarts only Grafana. It does not alter system services for acquisition, source data, RAW, staging, datasource permissions, listener binding, firewall, or account memberships. Review the printed status and verify Grafana API and data panels after execution.

Rollback command:

```sh
sudo bash gfo-analytics/cfi-air-quality-monitor/deploy/grafana-admin-viz002-rollback.sh \
  "$PWD/gfo-analytics/cfi-air-quality-monitor"
```

Rollback restores the saved transform, register, and provisioned dashboards, runs the analytics pipeline against the existing staging snapshot, and restarts Grafana. It does not restore or rewrite evidence data.

Clean installation also copies the contract register adjacent to `sync_analytics.py`; this is required because the transform validates and loads that register at runtime.

## Validation status

Repository-side SQLite query, station-selection, deterministic deduplication, source-time, DST, gap delimiter, read-only datasource, snapshot replacement, backup/rollback, and existing regression tests are run before delivery. Authenticated Grafana datasource API execution and a real runtime smoke test remain an administrator-side acceptance step because credentials and access to the `cfi-aqm` service environment are unavailable to this session. Do not report runtime acceptance until that evidence is collected.
