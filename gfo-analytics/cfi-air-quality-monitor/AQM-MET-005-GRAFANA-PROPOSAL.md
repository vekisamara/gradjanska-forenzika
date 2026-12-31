# AQM-MET-005 — RHMZRS Grafana dashboard proposal

**Dashboard title:** CFI-AQM — RHMZRS Banja Luka Reference  
**Proposed UID:** `rhmzrs-banja-luka-reference`  
**Status:** proposal only; no dashboard JSON, datasource or deployment is included

## Data source boundary

Use a future dedicated read-only SQLite analytics datasource and sanitized snapshot sourced only from the RHMZRS reference store. Grafana must not reach the original RHMZRS evidence database, RAW directory, request gate or credentials. The datasource UID, path and provisioning contract must be reviewed with the future publisher deployment. Do not reuse the METAR datasource or any municipal datasource.

## Layout

Follow the accepted MET-004 visual pattern: compact top cards in a 24-column grid, then two-column charts/tables, neutral meteorological coloring, visible source and interpretation notice, 24-hour default only after timezone semantics are confirmed, and five-minute UI refresh only when the publication refresh interval has been approved.

### Current observation cards

- Air temperature (°C).
- Relative humidity (%).
- Pressure (hPa), explicitly labelled `reference unconfirmed` until the pressure reduction is established.
- Wind speed (m/s).
- Wind direction as the exact source cardinal string; no degrees conversion until convention is documented.
- Maximum wind gust (m/s), with its averaging period unresolved.
- 24-hour precipitation (mm), clearly separated from instantaneous values.
- Exact source timestamp string and acquisition age, displayed as separate semantics.

For `*`, `-`, null and invalid values, show distinct labels based on preserved raw state; never coerce them to zero. A number is shown only if source parsing and the relevant measurement contract permit it.

### Historical and diagnostic views

Until the source timestamp timezone and daylight-saving behavior are confirmed, use an observation table ordered by source-provided timestamp text. Do not emit a Grafana UTC time-series frame from naive timestamps. After written confirmation, a separately reviewed transform may add an unambiguous UTC column while preserving the raw string.

Provide a diagnostic table with source station ID/name, raw timestamp, first-seen/acquisition UTC, response digest, row revision digest, raw field values and quality/missing markers. Report endpoint acquisition health separately from observation freshness; the source has not documented its update cadence.

## Method limits

Do not make cross-source comparisons or claim that the automatic station represents all Banja Luka. Do not call the generic pressure value sea-level pressure, station pressure or METAR altimeter setting until confirmed. Do not convert cardinal wind directions to degrees or infer calm/variable semantics. The dashboard is a proposal contingent on source reuse permission and operator answers listed in `AQM-MET-005-BASELINE-v0.1.md`.
