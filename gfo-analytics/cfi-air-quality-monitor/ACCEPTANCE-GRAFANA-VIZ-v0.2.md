# CFI-AQM Grafana v0.2 acceptance record

## Candidate

- Branch: `dev/cfi-aqm-viz-002`
- Runtime deployment: **not performed**
- Phase 0 baseline: `VIZ-BASELINE-v0.2.md`
- Methods: `ANALYTICAL-METHODS-v0.2.md`
- Deploy/rollback: `GRAFANA-VIZ-v0.2.md`

## Acceptance matrix

| Area | Candidate evidence | Status |
|---|---|---|
| Evidence acquisition and source/RAW preservation | Candidate changes only sanitized analytics transformation, measurement register, dashboard files, tests, and admin scripts; no collector units or evidence paths are changed | PASS by diff review; runtime state still needs admin preflight |
| Stable pollutant series identity and source-time axis | SQL returns UTC epoch `time`, stable station metric, numeric value; raw timestamp is absent from series labels | PASS in synthetic SQLite execution |
| Duplicate acquisition handling | Trends deduplicate source revisions without joining acquisition links; diagnostics retain links | PASS in synthetic query execution |
| Significant gaps | SQL adds NULL delimiter after gaps greater than 900 seconds; no imputation | PASS in synthetic query execution |
| DST and ambiguous source timestamps | ambiguous/nonexistent wall times remain without UTC; excluded from source-time charts | PASS in existing unit tests |
| Station selection and time-range filtering | SQL expands one, multiple and All selections; all dashboard target SQL executes on synthetic schema | PASS in SQLite; Grafana API interpolation still needs runtime smoke test |
| Units and thresholds | Register marks current fields UNCONFIRMED; no thresholds/conversions in dashboards | PASS by register and query inspection |
| Datasource runtime execution | Current Grafana returned 401 without credentials during Phase 0 audit | PENDING administrator validation |
| Runtime integrity/timers and actual chart rendering | Not verifiable without host administrator/service-account access | PENDING administrator validation |
| Rollback | Root-only snapshots of transform/register/dashboard directory; no collector/evidence paths in scripts | PASS by script/test inspection; runtime rollback not exercised |

## Remaining limitations

The live endpoint response does not supply unit and averaging-period metadata, so charted values remain raw numeric observations. Wind measurements also lack confirmed unit and direction convention; no wind rose or quantitative meteorological association is shown. Source time labels that are ambiguous or invalid are diagnostic-only and excluded from UTC trend charts. Runtime Grafana data-frame execution and the live post-deploy host state are not claimed as tested.
