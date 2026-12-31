# AQM-MET-004 acceptance record

## FIX01 production acceptance supplied by owner

At approximately 2026-12-31 19:36–19:37 CET, the owner reported the FIX01 payload active on `dva` with these backend checks PASS: standalone publisher, SQLite integrity, Grafana read-only access, source evidence isolation, staging isolation, Grafana 13.4.1 health, datasource/dashboard function through Grafana UI, and all three METAR timers active. FIX01 backup recorded: `/var/backups/cfi-aqm-met-004/fix01-20261231T183404Z`.

The owner’s visual check saw numeric values, time-series charts, acquisition statistics, evidence-integrity information and the original METAR report. Reported values were 16 °C, derived RH 48%, dew point 5 °C, wind speed 7.72 m/s, gust 13.4 m/s, altimeter 1004 hPa and observation age 36 minutes.

This evidence accepts the FIX01 backend and basic dashboard function. It does not close the presentation defects addressed by FIX02: the layout, timestamp card and latest direction display still require visual verification after the dashboard-only correction.

The owner also confirmed staging mode `2700`, inherited from the analytics directory's setgid bit, with publisher ownership and effective staging isolation. `0700` and `2700` are both accepted; no production permission change was required.

## FIX02 focused development validation

- [x] Dashboard panel coordinates stay within the 24-column grid and no panels overlap.
- [x] Eight latest-value cards occupy two rows of four.
- [x] Four time-series panels occupy equal-width two-column layout.
- [x] Latest timestamp SQL returns UTC epoch milliseconds and age; compatible with Stat rendering.
- [x] Latest wind display distinguishes numeric direction, VARIABLE, CALM, NOT_REPORTED and DIRECTION UNDECODED using the same latest observation as the original-report panel.
- [x] Synthetic cases confirm wind display state against the exact selected METAR report.
- [x] Neutral Stat color treatment; RH uses `%`; no pressure-based health coloring.
- [x] Existing Grafana installation is not extended with a wind-rose plugin; native direction distribution remains.
- [x] All dashboard SQL queries execute against synthetic analytics data.
- [x] UTC, 24-hour default range and 5-minute refresh remain set.

Focused dashboard validation: `python3 -m unittest tests.test_metar_analytics -v` — 6 tests PASS. Payload checksums pass.

## FIX02 production status

- NOT ASSESSED — corrected dashboard has not been deployed or visually checked on `dva`.
- NOT ASSESSED — post-reload Grafana panel layout, timestamp, exact latest direction and table readability.
- NOT ASSESSED — dashboard-only provisioning reload on production.

No production deployment, Grafana restart, timer change, data modification or live API request was made for FIX02.
