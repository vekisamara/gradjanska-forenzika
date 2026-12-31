# AQM-MET-004 acceptance record

## FIX01 production acceptance supplied by owner

At approximately 2026-12-31 19:36–19:37 CET, the owner reported the FIX01 payload active on `dva` with the standalone publisher, SQLite integrity, Grafana read-only access, source evidence isolation, staging isolation, Grafana 13.4.1 health, datasource/dashboard UI function, and all three METAR timers passing. FIX01 backup: `/var/backups/cfi-aqm-met-004/fix01-20261231T183404Z`.

The owner saw numeric values, time-series charts, acquisition statistics, evidence integrity and the original METAR report. Reported values: 16 °C, derived RH 48%, dew point 5 °C, wind speed 7.72 m/s, gust 13.4 m/s, altimeter 1004 hPa and observation age 36 minutes.

The owner confirmed staging mode `2700`, inherited from the parent setgid bit, with publisher ownership and effective staging isolation. Modes `0700` and `2700` are accepted; no production permission change was needed.

## FIX02 production acceptance supplied by owner

The owner reported FIX02 payload `af432bac2399a5b1b6a01c5a06c3fc1a4a51a7b7` deployed successfully: dashboard provisioning reload PASS, authenticated dashboard API PASS, Grafana health PASS, all three METAR timers active, three consecutive periodic analytics publications PASS, and no Grafana restart. Backup: `/var/backups/cfi-aqm-met-004/fix02-dashboard-20261231T185030Z`.

Screenshots at approximately 19:54 CET confirmed the 24-column layout, two rows of four Stat panels, two-column charts, neutral colors, RH unit, timestamp, observation age, interpretation notice and readable tables. The supplied latest report was `METAR LQBK 311830Z 18015KT CAVOK 16/05 Q1004 NOSIG` at 2026-12-31 18:30 UTC. Owner identified the direction Stat as `No data` instead of 180° S and missing gust as blank instead of `NOT REPORTED`. FIX03 targets only these two remaining value-rendering defects.

## FIX03 focused development validation

- [x] Production report added as a one-report regression fixture from owner-supplied fields; it includes direction 180°, no gust field and the exact report text.
- [x] Direction Stat query returns numeric degrees; query-only negative state codes map to VARIABLE, CALM, NOT REPORTED or UNDECODED. Value 180 maps to `180° S`.
- [x] Missing gust remains SQL NULL and the Stat field config renders `NOT REPORTED`; it is not converted to zero and cannot carry a prior report value.
- [x] Direction and gust queries rank the latest report with the same epoch/report-ID ordering as the latest original-report table.
- [x] Existing FIX02 layout, colors, UTC, 24-hour default, five-minute refresh and all other panel queries remain.
- [x] Dashboard JSON and SQL query compatibility tests pass; payload checksums pass.

Focused command: `python3 -m unittest tests.test_metar_analytics -v` — 7 tests PASS.

Actual Grafana Stat rendering is **NOT ASSESSED** for FIX03: this development environment has no active Grafana server or locally available Grafana image. The production correction has not been deployed.

## FIX03 production status

- NOT ASSESSED — dashboard-only provisioning reload and Grafana 13.4.1 value-mapping rendering.
- NOT ASSESSED — visual confirmation of `180° S`, categorical direction states and `NOT REPORTED` gust after owner deployment.

No production deployment, restart, timer or data change, permission change, or additional live API request was made for FIX03.

## FIX03 production visual acceptance supplied by owner

On 2026-12-31 at approximately 20:06 CET, the owner reported successful dashboard-only deployment of payload `4d73aa1c64a495bb97b9307b82b5397e36946b00`. The owner screenshot confirms wind direction `180° S`, missing gust `NOT REPORTED`, and preservation of the accepted FIX02 dashboard layout. The latest report remained at 2026-12-31 18:30 UTC with temperature 16 °C, derived RH 48%, wind speed 7.72 m/s, and altimeter setting 1004 hPa. This owner-reported screenshot is the visual acceptance evidence; no new development-side production checks are claimed.

## Governance deviation

The owner-reported branch push for FIX03 was accepted by the remote with a branch-protection bypass notice. This is recorded as a governance deviation. No repository protection setting was changed. Future changes must use the authorized review path; no additional protection bypass is authorized or performed here.
