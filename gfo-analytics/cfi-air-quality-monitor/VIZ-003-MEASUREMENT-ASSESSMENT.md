# VIZ-003 measurement availability and contract assessment

Assessment date: 2026-12-31. See [`MCV-001-FINDINGS.md`](MCV-001-FINDINGS.md), [`MCV-001-EVIDENCE-REGISTER.csv`](MCV-001-EVIDENCE-REGISTER.csv), and the existing `deploy/measurement-contract-v0.2.csv`.

## Available analytical fields

The sanitized analytics schema has `observation.field`, `raw_value`, `numeric_value`, and `unit`; `sample_revision` carries `period`, `source_time_raw`, `source_time_utc`, `source_time_status`, `source_time_local_order`, `first_seen_utc`, and `payload_digest`. The feed parser exposes these fields for each of the three city stations:

| Field group | Fields in current register | Requested display | Contract result |
|---|---|---|---|
| Meteorology | `temperature`, `humidity`, `wind_speed`, `wind_direction`, `pressure` | temperature °C; humidity %; wind m/s and degrees; pressure if comparable | All station/field rows `UNCONFIRMED`; units, periods and wind convention absent |
| EAQI pollutants | `PM2.5`, `PM10`, `NO2`, `SO2`, `O3` | hourly EAQI and pollutant concentrations | All station/field rows `UNCONFIRMED`; units and averaging periods absent |
| Supplementary | `CO`, `NO`, `soot`, `noise` | optional raw indicators | All station/field rows `UNCONFIRMED`; no threshold or conversion allowed |

There are 14 fields for each of three stations (42 rows), all overall contract status `UNCONFIRMED`. Direct City UI code gives provisional mapping/unit cues for five pollutant cells, but the API provides positional cells without unit/window metadata. Those cues do not activate aggregates or EAQI. Raw values appear in individual station Stat panels when present; supplementary values remain in the detail table.

## Timestamp and period findings

The currently parsed source wall time has no explicit UTC offset or verified timezone. The analytics transformation intentionally stores `source_time_utc=NULL` and `timezone_unconfirmed`; it retains `source_time_raw` and a local-wall ordering key. The current/previous-hour/previous-day labels are observed feed slots, not a confirmed pollutant averaging period. Therefore source observation age, source-time trends over Grafana time filters, hourly EAQI and time-aligned means are not assessed.

`first_seen_utc` and acquisition completion are retained for receipt diagnostics only. They are not represented as source observation timestamps or used to manufacture a historical pollution curve. The owner-supplied timestamp pair gives a 100-second residual under a Europe/Sarajevo winter-time hypothesis. Cross-history statistics are not assessed due to the current account’s lack of source DB read access and interactive sudo requirement. A read-only audit script is included.

## Evidence needed to confirm contracts

For every station/field, the contract register needs a source operator/API specification or written confirmation that identifies the exact field mapping, unit, averaging/window semantics, validity flags or sentinel values, and timestamp timezone/DST convention. For EAQI, the source must additionally confirm complete one-hour averages in µg/m³, station classification (traffic/background/industrial), and the timestamp/hour to which each value applies. For meteorology, confirm temperature/humidity/pressure/speed units plus whether wind direction is a direction **from** or **to**, its reference north, and calm-wind encoding.

Until evidence is available and the register has been reviewed, the dashboard displays `NOT ASSESSED` for calculated means, source freshness, EAQI and wind visualization. Available raw temperature, humidity, wind speed, wind direction, PM2.5 and PM10 values have individual station Stat panels with neutral styling. Missing numeric observations display `NO VALID OBSERVATION`; contract uncertainty is shown separately in labels and the evidence table. A blank or missing observation remains missing, never zero.

## Progressive activation

| Parameter group | Current visual | Calculation status |
|---|---|---|
| Temperature, humidity, wind speed/direction | Raw station Stat cards; units/semantics unconfirmed | No mean, freshness, compass or wind rose |
| PM2.5 and PM10 | Raw station Stat cards; provisional City UI unit cue µg/m³, period unconfirmed | No mean, threshold or EAQI input |
| O3, SO2 and NO2 | Raw detailed table; provisional City UI unit cue µg/m³, period unconfirmed | No EAQI input |
| CO, NO, soot, noise and pressure | Raw detailed table; current units/periods unresolved | No derived calculation |

Fields can be promoted one at a time. EAQI also requires a confirmed station class and enough valid, complete hourly pollutant inputs for each station.
