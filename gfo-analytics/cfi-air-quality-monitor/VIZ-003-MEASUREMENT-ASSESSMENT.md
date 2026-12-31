# VIZ-003 measurement availability and contract assessment

Assessment date: 2026-12-31. Source register: `deploy/measurement-contract-v0.2.csv`.

## Available analytical fields

The sanitized analytics schema has `observation.field`, `raw_value`, `numeric_value`, and `unit`; `sample_revision` carries `period`, `source_time_raw`, `source_time_utc`, `source_time_status`, `source_time_local_order`, `first_seen_utc`, and `payload_digest`. The feed parser exposes these fields for each of the three city stations:

| Field group | Fields in current register | Requested display | Contract result |
|---|---|---|---|
| Meteorology | `temperature`, `humidity`, `wind_speed`, `wind_direction`, `pressure` | temperature °C; humidity %; wind m/s and degrees; pressure if comparable | All station/field rows `UNCONFIRMED`; units, periods and wind convention absent |
| EAQI pollutants | `PM2.5`, `PM10`, `NO2`, `SO2`, `O3` | hourly EAQI and pollutant concentrations | All station/field rows `UNCONFIRMED`; units and averaging periods absent |
| Supplementary | `CO`, `NO`, `soot`, `noise` | optional raw indicators | All station/field rows `UNCONFIRMED`; no threshold or conversion allowed |

There are 14 fields for each of three stations (42 rows), all status `UNCONFIRMED`. Numeric values are shown only as source numeric values with the contract state alongside them.

## Timestamp and period findings

The currently parsed source wall time has no explicit UTC offset or verified timezone. The analytics transformation intentionally stores `source_time_utc=NULL` and `timezone_unconfirmed`; it retains `source_time_raw` and a local-wall ordering key. The current/previous-hour/previous-day labels are observed feed slots, not a confirmed pollutant averaging period. Therefore source observation age, source-time trends over Grafana time filters, hourly EAQI and time-aligned means are not assessed.

`first_seen_utc` and acquisition completion are retained for receipt diagnostics only. They are not represented as source observation timestamps or used to manufacture a historical pollution curve.

## Evidence needed to confirm contracts

For every station/field, the contract register needs a source operator/API specification or written confirmation that identifies the exact field mapping, unit, averaging/window semantics, validity flags or sentinel values, and timestamp timezone/DST convention. For EAQI, the source must additionally confirm complete one-hour averages in µg/m³, station classification (traffic/background/industrial), and the timestamp/hour to which each value applies. For meteorology, confirm temperature/humidity/pressure/speed units plus whether wind direction is a direction **from** or **to**, its reference north, and calm-wind encoding.

Until evidence is available and the register has been reviewed, the dashboard displays `NOT ASSESSED` for calculated means, freshness, EAQI and wind visualization. A blank or missing observation remains missing, never zero.
