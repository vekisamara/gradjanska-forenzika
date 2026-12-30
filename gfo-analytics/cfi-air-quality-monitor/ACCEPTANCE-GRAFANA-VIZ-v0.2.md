# CFI-AQM Grafana v0.2 acceptance record

## Candidate

- Branch: `dev/cfi-aqm-viz-002`
- Runtime deployment: **not performed**
- Phase 0 baseline: `VIZ-BASELINE-v0.2.md`
- Corrective review response: `VIZ-002-FIX01-ACCEPTANCE.md`
- Methods: `ANALYTICAL-METHODS-v0.2.md`

## Candidate acceptance matrix

| Area | Candidate evidence | Status |
|---|---|---|
| Evidence acquisition and source/RAW preservation | Changes affect sanitized analytics and dashboards; no collector units or evidence paths are changed | PASS by diff review; host state **NOT ASSESSED** |
| Stable station series and global timestamp order | One stable metric per station; results ordered `time,metric`; single-point markers configured visible | PASS in synthetic SQLite/JSON checks; actual plugin frames **NOT ASSESSED** |
| Source time semantics | Source zone is unconfirmed; no source UTC instant is invented. Charts use labelled first-seen time; latest table age is not assessed | PASS for conservative handling; source/operator contract **NOT ASSESSED** |
| Duplicate acquisition handling and corrections | Trend SQL does not join acquisition links; separate revisions remain visible. Latest selection uses parseable source wall label and deterministic revision, not last reacquisition | PASS in synthetic query tests |
| Acquisition diagnostics and repeated links | `julianday()` filters support UTC `Z`, offsets, fractions and inclusive bounds | PASS with exact same-day/cross-midnight synthetic results; Grafana API frame **NOT ASSESSED** |
| Coverage | Window is first-seen time; timezone-unconfirmed and unparsed labels counted separately | PASS with exact synthetic counts |
| Gap behavior | NULL delimiter is a 900-second operational heuristic, with no interpolation | PASS in synthetic query tests; publication cadence **NOT ASSESSED** |
| Units and thresholds | All 42 register entries are `UNCONFIRMED`; no threshold or conversion is enabled | PASS by register and query inspection |
| Recovery | Owner/group/mode/xattrs and contents validated; staged atomic restore and unique snapshots | PASS in isolated tests; live rollback **NOT ASSESSED** |
| Analytics serialization and fresh-generation verification | Root-controlled no-follow shared lock plus schema/integrity/contract-count check; approved timer/mask/drain transition gate | PASS by code/test review; systemd runtime **NOT ASSESSED** |
| Authenticated Grafana query/rendering | Credentials and target runtime unavailable to this session | **NOT ASSESSED** |
| Timers, RAW manifest and host health | Not checked on target | **NOT ASSESSED** |

## Deferred scope

Rolling averages, spatial differential/heatmaps, verified thresholds, external meteorology, and pollution/wind roses are not delivered or accepted. Runtime Grafana data-frame execution and the live post-deploy host state are not claimed as tested. See the corrective review response for each finding and owner-side steps.
