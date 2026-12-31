# VIZ-003 aggregation and European AQI methodology

## EAQI source and version

The category bands implemented in the deterministic helper are the final revised EEA European Air Quality Index bands in **ETC HE Report 2024/17, Table 5.2**, presented by the current [EEA European Air Quality Index](https://airindex.eea.europa.eu/AQI/) page. The EEA index is an hourly short-term communication index. It is not an air-quality standards compliance measure or a long-term annual indicator. This dashboard does not use US EPA AQI thresholds.

All five concentration inputs use a **1-hour reference period** and **µg/m³**. The published bands are:

| Pollutant | Good | Fair | Moderate | Poor | Very poor | Extremely poor |
|---|---:|---:|---:|---:|---:|---:|
| PM2.5 | 0–5 | 6–15 | 16–50 | 51–90 | 91–140 | >140 |
| PM10 | 0–15 | 16–45 | 46–120 | 121–195 | 196–270 | >270 |
| O3 | 0–60 | 61–100 | 101–120 | 121–160 | 161–180 | >180 |
| NO2 | 0–10 | 11–25 | 26–60 | 61–100 | 101–150 | >150 |
| SO2 | 0–20 | 21–40 | 41–125 | 126–190 | 191–275 | >275 |

The five categories are applied to each pollutant separately. A station’s index category is the worst (highest) valid pollutant category at that station; its dominant pollutant is the pollutant that produces that category. Category order is ordinal and is never averaged.

## Station minimums and completeness

The EEA page requires a traffic station to have NO2 and at least one PM size for a fully qualifying station result. Background and industrial stations require NO2, O3 and at least one PM size. EEA describes hourly concentration values and marks stations without the station-type minimum as incomplete; its live station layer may also use explicitly identified model gap-filling. This CFI view does not gap-fill.

For CFI, every input used must be a valid, non-negative, explicitly confirmed hourly concentration in µg/m³ for the same source hour. Every required station-type pollutant must be present for that hour. The EEA public methodology defines the hourly input and minimum pollutant set but does not establish a universal within-hour percentage-completeness rule for this project. Therefore this implementation adds no invented percentage threshold; it requires the source to certify the reported field as a complete hourly value. Missing required input, unresolved timestamp, unconfirmed station type, or unconfirmed unit/window yields `NOT ASSESSED`.

The overall card uses the worst valid station category only and states the number of valid stations. This is a **CFI aggregation of monitored locations**, not an official or spatially representative Banja Luka city-wide AQI. If no station meets the gates, the card remains `NOT ASSESSED`.

## Category colors

The EEA viewer uses the six-category color sequence shown in its methodology presentation: Good `#00CFE0` (cyan), Fair `#00C99A` (green), Moderate `#FFFF66` (yellow), Poor `#FF0000` (red), Very poor `#C00000` (dark red), and Extremely poor `#7030A0` (purple). These colors are recorded for future status rendering. The current dashboard does not apply category colors to raw values or `NOT ASSESSED` results; unavailable results use neutral Grafana styling.

## Aggregation rules

- A normalized observation revision is identified by `sample_id`; repeated acquisition links do not create additional values. `(sample_id, field)` is deduplicated before calculations.
- Scalar means require confirmed matching unit and averaging period, a valid UTC source timestamp, and a non-stale observation. Contributors are distinct stations.
- Only observations with an exact common source timestamp are compared in one aggregate. The most recent timestamp cohort with eligible inputs is used; no time interpolation or acquisition-time alignment occurs.
- Station values receive equal weight. One contributor is explicitly named a single-station observation.
- Wind direction uses a speed-weighted circular/vector mean of meteorological **from** bearings in degrees clockwise from true north. Missing bearings and calm speeds are excluded. Opposing vectors that cancel return no representative direction. Until the feed confirms this unit/convention and speed units, no dashboard compass or wind rose is rendered.
- No means, units, health thresholds, conversion, or freshness status are inferred from numeric ranges.

## References

- [EEA European Air Quality Index and current methodology](https://airindex.eea.europa.eu/AQI/)
- [ETC HE Report 2024/17: EEA’s revision of the European Air Quality Index bands](https://www.eionet.europa.eu/etcs/etc-he/products/etc-he-products/etc-he-reports/etc-he-report-2024-17-eeas-revision-of-the-european-air-quality-index-bands/)
- [EEA methodology PDF, Table 5.2](https://www.eionet.europa.eu/etcs/etc-he/products/etc-he-products/etc-he-reports/etc-he-report-2024-17-eeas-revision-of-the-european-air-quality-index-bands/%40%40download/file/ETC%20HE%20Report%202024-17_Gonzalez%20Ortiz.pdf)
- [EEA presentation showing category color values](https://events.ecmwf.int/event/418/contributions/5131/attachments/2964/5053/AS2025_Marnane.pdf#page=12)

Methodology checked 2026-12-31. Band source: final proposal in the EEA/ETC HE report and live EEA viewer; colors are documented in the EEA methodology presentation, not inferred from Grafana’s palette.
