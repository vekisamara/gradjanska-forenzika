# MCV-001 municipal source and measurement contract findings

**Assessment date:** 2026-12-31  
**Dashboard baseline:** VIZ-003 FIX01, based on `f048ebb022b6bd456e017ff26fd388a177795b18`  
**Production changes:** none

## Evidence classes

- **Authoritative public operator material:** City of Banja Luka pages and reports published by the City. These are authoritative for what those pages/reports state, but not automatically for an undocumented current API field contract.
- **Direct source-interface evidence:** the current public page’s HTML/JavaScript and one live `blaq_read` API response inspected read-only on 2026-12-31. The API returned the expected root/station/series structure, three stations, three 14-cell slots per station, strings in the sampled cells, and naive timestamp labels. No response field supplied units, quality metadata, averaging definitions, timezone or station type.
- **Historical/empirical evidence:** published measurement reports from 2019–2022, the user’s single screenshot timestamp pair, and the one API shape observation. Historical report units/methods are not presumed to describe the current API feed.
- **Unsupported assumptions:** any timezone/DST interpretation from timestamp correlation alone; mapping old report averaging periods to current slots; assigning station type from neighborhood name; assigning meteorological units or wind direction convention without operator documentation.

## Public interface and API observations

The current City page identifies pollutant and meteorological fields and links to its live display. Its inline JavaScript contains a 14-name field list, an index-to-name map for O3/SO2/NO2/PM2.5/PM10, a µg/m³ cue for those mapped pollutant indices, a current/previous-hour/previous-day selector, and a `null`-to-“no data” display path. This is direct but **provisional** evidence: the source HTML snapshot also contained incomplete/inconsistent JavaScript fragments (`const order=;` and incomplete indexed expressions), so the cue has not been treated as a complete endpoint specification. The API itself returns positional `cells` rather than named fields or unit metadata.

The public City information table describes **daily regulatory/target/limit values**, with footnotes identifying exceptions such as CO in mg/m³ and noise in dB(A). Those values and footnotes are not labels for each live feed cell. Old public reports show method/unit/window combinations for their reporting exercises. For example, 2019/2022 reports show CO mg/m³ with 8h/24h values, SO2/O3/NOx-family µg/m³ with daily and selected one-hour outputs; a 2021 PM report shows PM2.5 and PM10 with BAS EN 12341:2015 gravimetric method. These establish historical report semantics only. They do not settle which of those outputs the current `current`, `previous_hour` and `previous_day` API slots contain.

The City’s 2024 announcement says monitoring on Centar, Borik and Paprikovac was contracted to the Institute for Protection and Ecology of Republika Srpska for two years. A separate later City statement refers to four automated stations. The public sources therefore do not establish that the current feed covers only these three sites forever, that the same operator/equipment remains in place, or the station classification needed for an EAQI station result.

## Field-level disposition

The machine-readable details are in [`MCV-001-EVIDENCE-REGISTER.csv`](MCV-001-EVIDENCE-REGISTER.csv). The existing 42-row analytics contract register remains UNCONFIRMED because its status covers the full field/unit/window contract.

| Feed field | Mapping | Current unit finding | Period/semantics | Activation |
|---|---|---|---|---|
| CO | Provisional cell 0 | Unresolved for current API; historical reports use mg/m³ | Unresolved; old reports include 8h and 24h outputs | Raw station card only |
| O3 | Provisional cell 1 | Provisional public UI cue µg/m³ | Unresolved; hourly/current mapping is not documented | Raw card; no EAQI |
| SO2 | Provisional cell 2 | Provisional public UI cue µg/m³ | Unresolved; old reports include 1h maximum and 24h outputs | Raw card; no EAQI |
| NO2 | Provisional cell 3 | Provisional public UI cue µg/m³ | Unresolved; old reports include 1h maximum and 24h outputs | Raw card; no EAQI |
| NO | Provisional cell 4 | Unresolved for current API; historical reports use µg/m³ | Unresolved; old reports include 24h output | Raw value in detail table |
| PM2.5 | Provisional cell 5 | Provisional public UI cue µg/m³ | Unresolved; no complete 1h definition | Raw card; no mean or EAQI |
| PM10 | Provisional cell 6 | Provisional public UI cue µg/m³ | Unresolved; no complete 1h definition | Raw card; no mean or EAQI |
| soot | Provisional cell 7 | Unresolved for current API | Unresolved | Raw value in detail table |
| noise | Provisional cell 8 | Unresolved for current API; public daily limit footnote says dB(A) | Unresolved | Raw value in detail table |
| temperature | Provisional cell 9 | Unresolved | Unresolved | Raw station card only |
| humidity | Provisional cell 10 | Unresolved | Unresolved | Raw station card only |
| pressure | Provisional cell 11 | Unresolved, including scale | Unresolved | Raw value in detail table |
| wind_speed | Provisional cell 12 | Unresolved | Unresolved | Raw station card only |
| wind_direction | Provisional cell 13 | Unresolved | Unresolved; from/to and north reference unknown | Raw station card only; no compass/rose |

**Missing/invalid values:** public page JS explicitly maps a JavaScript `null` cell to “Нема података”. The inspected API response had no null cells, so that behavior was not empirically observed in an actual response. Empty strings and non-numeric sentinels are unresolved. The collector currently stores the raw string and parses empty/non-numeric strings as NULL; that is collector behavior, not proof of all source invalid-value conventions.

**Timestamp:** the API field is a naive `DD-MM-YYYY HH:MM:SS` label. No offset, timezone, DST fold, clock basis, or timestamp-generation event is provided in the endpoint response. The UI’s display of the timestamp is not a timezone declaration.

**Station class:** no reviewed City page or historical report classifies Borik, Centar or Paprikovac as traffic, background or industrial for the EAQI minimum-pollutant rules.

## Screenshot timestamp pair and accumulated history

The supplied pair (source label `31-12-2026 02:56:00`, first-seen `2026-12-31T01:57:40Z`) is consistent with interpreting the source label as Europe/Sarajevo winter local time, leaving a 100-second delay. It is also only one pair. It cannot establish UTC offset, DST behavior, clock accuracy, or whether the source timestamp means instrument time, interval end, data refresh time or publication time.

The requested accumulated-history analysis is **NOT ASSESSED** in this change. The SSH account available to the implementation has no read permission to the source DB or analytics DB, and non-interactive `sudo -u cfi-aqm` required an administrator password. No access-control change or production data read was attempted. A narrowly scoped read-only audit is prepared at `deploy/mcv001_timestamp_audit.py`; it emits counts and latency summaries only, never individual timestamps or measurement values. After staging the reviewed commit on `dva`, the owner can run:

```sh
sudo -u cfi-aqm /usr/bin/python3 "$PROJECT_DIR/deploy/mcv001_timestamp_audit.py" \
  --db /var/lib/cfi-aqm-analytics/analytics.sqlite3
```

The report compares two explicitly labelled hypotheses (source wall time treated as UTC and as Europe/Sarajevo), counts malformed/ambiguous/nonexistent labels by feed slot, and summarizes first-seen delays. Even a strong Europe/Sarajevo correlation remains empirical evidence, not authoritative confirmation.

## Written confirmation needed from the monitoring operator

Please answer these against the **current API and installed instruments**, not only older reports:

1. Provide the versioned schema/specification for `action=blaq_read`, including the exact meaning and order of `series[]`, `cells[]`, `time`, `values`, `categories`, `index`, and `drivers`.
2. For each of all 14 fields, state the exact unit, whether the feed value is instantaneous, interval mean, maximum, or another statistic, and the exact start/end and averaging period for each of the three slots.
3. Define timestamp provenance and timezone: device, gateway or server clock; UTC offset/zone; whether labels are sample time, interval end or publication time; clock synchronization; and the DST fold/gap rule. Confirm whether Europe/Sarajevo is intended year-round.
4. List all missing/invalid sentinels and validity/quality flags (`null`, empty string, `-`, numeric sentinels, rejected/maintenance states), and whether zero is a valid reading for each field.
5. For each station and field, identify device/model, reference or indicative class, measurement method/standard, calibration/QA status and effective dates. Identify the applicable station type (traffic/background/industrial) and siting classification for Borik, Centar and Paprikovac.
6. State temperature, humidity, pressure and wind speed units and averaging windows. For wind direction, specify degrees or other unit, clockwise/counter-clockwise orientation, true/grid/magnetic north, direction-from versus direction-to, calm encoding and whether direction is synchronized with speed.
7. Confirm whether current PM2.5/PM10 field values are hourly averages in µg/m³ and whether any correction, smoothing, aggregation or sensor-specific conversion is applied before publication.
8. Confirm whether the current API feed is still operated under the City/Institute arrangement announced in 2024 and identify any equipment, schema or station changes since then.

## References

- [Current City of Banja Luka air-quality page](https://www.banjaluka.rs.ba/gradjani/podaci-o-kvalitetu-vazduha/)
- [Public JSON endpoint](https://www.banjaluka.rs.ba/wp-admin/admin-ajax.php?action=blaq_read)
- [City announcement: live reporting and monitoring contract, 5 Jan 2024](https://starisajt.banjaluka.rs.ba/prvi-put-podaci-o-kvalitetu-vazduha-u-realnom-vremenu/)
- [City statement on automated stations and monitored pollutants](https://starisajt.banjaluka.rs.ba/mandic-kvalitet-vazduha-u-nasem-gradu-mjere-cetiri-mjerne-stanice/?sr_pismo=lat)
- [City 2022 measurement report (method/unit/window examples)](https://starisajt.banjaluka.rs.ba/wp-content/uploads/2022/11/28-31.10.2022..pdf)
- [City 2021 PM2.5/PM10 report (BAS EN 12341:2015 historical evidence)](https://starisajt.banjaluka.rs.ba/wp-content/uploads/2021/11/29.10.2021.-04.11.2021..pdf)
- [VIZ-003 data-contract baseline](DATA-CONTRACT-v0.1.md)
