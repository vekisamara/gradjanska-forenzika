# AQM-003A PurpleAir adapter baseline v0.1

**Status:** isolated prototype; live API disabled  
**Research date:** 2026-12-31  
**Source identity:** `purpleair`  
**Production status:** not deployed; no API request made

## Scope and boundaries

This adapter reads PurpleAir data as an independent source. It does not write to the municipal collector database, RAW archive, daily manifests, analytics database, dashboards, or systemd units. PurpleAir sensor IDs use their own source namespace (`purpleair:<sensor_index>`); they must never be aliased to `bl-borik`, `bl-centar`, or `bl-paprikovac`.

The first prototype uses the documented real-time **Get Sensors Data** endpoint (`GET /v1/sensors`) and can request multiple configured sensor IDs in one call. Historical retrieval is documented separately as **Get Sensor History**; it is not automatically used for polling or gap backfill. API-key access, point budgeting, sensor discovery, and collection are all off by default. The prototype rejects live access unless a caller explicitly passes authorization and supplies a separate budget ledger whose request ceiling was set from the current PurpleAir billing portal.

## API and data contract findings

| Topic | Finding and implementation consequence |
|---|---|
| Authentication | PurpleAir documents read keys created through its developer portal. The prototype sends `X-API-Key`; it excludes credentials from request URLs, RAW metadata, errors and logs. A private sensor read key may also be required for private sensors. |
| Response | The current sensor endpoint returns JSON by default in a columnar `fields` plus `data` shape. The parser checks this shape and preserves the exact response bytes before normalization. Unknown or invalid responses remain available as RAW evidence if a caller archives the response. |
| Sensor identity/location | Preserve `sensor_index`, `name`, `latitude`, `longitude`, and raw `location_type`. PurpleAir defines location type 0 as outside and 1 as inside. The value is owner-entered metadata, so it is recorded as declared classification, not independently verified placement. Unknown values remain unknown. |
| Time | Preserve raw `last_seen` and parse a valid Unix epoch to UTC. Preserve acquisition request/completion UTC separately. Missing or invalid `last_seen` is flagged; acquisition time is not substituted. |
| A/B channels | Preserve channel-specific fields independently (`*_a`, `*_b`) and their channel identity. Keep aggregate fields separate when returned. Channel flags/confidence are quality indicators when requested and available. PurpleAir states that `confidence` is available for current data but is not retained by historical endpoints; history coverage for a quality field must therefore be marked unavailable rather than imputed. |
| PM outputs and units | Keep PurpleAir output names exactly (`pm2.5_atm_a`, `pm2.5_cf_1_a`, `pm2.5_alt_a`, etc.). These are distinct source outputs; no additional CFI correction is applied. PM mass outputs are labelled µg/m³, API temperature °F, and relative humidity %. Pressure's unit is **UNCONFIRMED** in this project contract and is emitted without a unit. Preserve raw numeric values and field names so later unit-contract changes do not rewrite evidence. |
| AQI/corrections | The API does not provide all map-derived AQI/conversion layers. No EPA, ALT, humidity, or local correction is silently applied. Any future derived correction must be a separately versioned, inspectable analytical transform. |

PurpleAir's research guidance says sensor temperatures/humidity are measured inside the enclosure and may not represent ambient conditions. The adapter therefore stores them as PurpleAir sensor values, not a verified meteorological station measurement. Channel agreement and flags are quality evidence, not a complete calibration or regulatory validation.

## API cost, quota, and rate limit assessment

PurpleAir documents a points-based API. Its current public getting-started article says new API users receive 1,000,000 points, with further points available for purchase. Cost depends on the request base and returned rows/fields; the exact per-field pricing table is behind the authenticated developer billing portal. A 2023 PurpleAir pricing article publishes historical purchase tiers, but that schedule is not treated as a current quote. Owner sensor data may receive different billing treatment; that does not establish free access to public third-party sensors.

For a five-minute polling interval, one batched request per interval is **288 requests/day or 105,120 requests/year** before retries. The point cost cannot responsibly be calculated until the owner selects the exact sensor list and field list and checks the current billing portal. Before live use, record the portal's point estimate, set a conservative per-call ceiling, daily point cap and daily request cap, and obtain explicit approval for any paid credits. No paid API consumption is authorized by this baseline.

PurpleAir's API guidance recommends minimizing requests, batching real-time sensor reads, requesting only required fields, using `modified_since` when a prior timestamp is available, and avoiding polling more frequently than needed; sensors normally report about every two minutes. The prototype accepts an optional `modified_since` Unix timestamp from its caller. A production runner must persist that high-water mark separately and advance it only after the exact response is archived and validated. Historical requests are rate limited; PurpleAir's guidance recommends at least one second between historical calls. The prototype applies its own interval and daily request/point reservation ledger, does not retry immediately, honors `Retry-After`, and applies source-local backoff for rate-limit, server and transport failures. It does not share or change the municipal collector's retry state.

Historical availability is described by PurpleAir as extending to the early network period (around 2016), but is endpoint-, sensor-, and averaging-dependent. PurpleAir's published request-size guidance lists limits from 30 days for real-time resolution, through 60 days for 10-minute averages, up to years for coarser averages. Those limits and sensor-specific history must be rechecked in the official API docs before any backfill. Historical queries are one sensor per call in the documented interface and can consume substantially more points; no historical request is part of this prototype.

## Banja Luka and nearby coverage

No authenticated PurpleAir API call or live map-data request was made. A third-party AQICN validation page identifies a candidate Banja Luka location as **Purple Air 37541** (Nikole Pašića). The page itself warns that its published readings are invalid at publication time. This is only a location lead for a later owner-authorized official map/API check, not confirmation that the sensor is currently public, online, correctly geolocated, or outdoors. The number and distribution of other current sensors in Banja Luka and the surrounding area are **NOT ASSESSED**.

The next coverage review should use the official PurpleAir map or API with an owner-approved point budget, list sensor IDs and coordinates in a review-only inventory, label inside/outside as owner-declared, check freshness and channel availability, and document gaps in the city/nearby region. Do not add sensor data to the repository or conflate it with municipal stations.

## Prototype configuration and limits

`src/cfi_aqm_sources/adapter.py` defines the reusable `SourceAdapter`, `AcquisitionPlan`, and provider-neutral `SourceResponse` contract. `src/cfi_aqm_sources/purpleair.py` implements PurpleAir request construction, raw response capture, parsing, source-local backoff and budget reservation. The request adapter defaults to `live_authorized=False`; tests use only `fixtures/purpleair/sensors-data.synthetic.json` and a fake transport.

An owner-authorized future configuration must supply:

- the sensor IDs and exact requested fields;
- polling interval (default plan: 300 seconds);
- max calls/day and max points/day;
- a conservative points-per-call ceiling copied from a current portal estimate;
- a separately managed `PURPLEAIR_API_READ_KEY`;
- a separate source RAW root and provenance index/database.

If the cost ceiling is unknown, the live request path must stay disabled. Failed requests consume a reserved request/point budget because the provider may have received them. Existing municipal acquisition remains independent.

The prototype's suggested minimal field set is declared as `DEFAULT_FIELDS` in `purpleair.py`: sensor metadata, last-seen time, both A/B channels for PM1.0/PM2.5/PM10 ATM output, both PM2.5 CF=1 and ALT outputs, temperature, humidity, pressure, channel flags, and confidence. This is a request template, not a fixed billing choice; owners may remove fields after confirming research needs and recalculating the current point ceiling.

## Proposed production integration procedure

1. Owner reviews the PurpleAir terms, attribution requirements, key scope, current point table, cost estimate, and candidate sensor coverage.
2. Owner explicitly authorizes a bounded live API trial and any paid-credit ceiling; install the key only in a service environment/secret store, never in repository files.
3. Deploy the adapter under a separate service identity, data directory, budget ledger and RAW archive. Do not change municipal units, database, manifests, Grafana, or timers in the first trial.
4. Collect at the approved interval, retain exact API response bytes and SHA-256, and verify each normalized record against the corresponding raw response.
5. Review error/backoff behaviour, point consumption, sensor freshness, indoor/outdoor declaration and channel indicators for at least a bounded acceptance window.
6. Only after separate approval, propose an analytics copy/view that preserves source identity and has read-only Grafana access. Any dashboard change remains a later review.

## Sources

- [PurpleAir API documentation](https://api.purpleair.com/) — endpoint reference and field list.
- [About the PurpleAir API](https://community.purpleair.com/t/about-the-purpleair-api/7145) — real-time and history interfaces, data scope, points overview.
- [API pricing](https://community.purpleair.com/t/api-pricing/4523) — point pricing model and dated example tiers; check current portal before budgeting.
- [Calculate an API call's point cost](https://community.purpleair.com/t/how-do-i-calculate-my-api-calls-point-cost/8736) — base + returned row/field cost and portal estimator.
- [API use guidelines](https://community.purpleair.com/t/api-use-guidelines/1589) — batching, limiting fields, `modified_since`, request efficiency and cadence.
- [Historical request limits and rate limiting](https://community.purpleair.com/t/loop-api-calls-for-historical-data/4623) — documented interval limits and spacing guidance.
- [API field descriptions](https://community.purpleair.com/t/api-fields-descriptions/4652) — channel and historical-field behavior.
- [PurpleAir research quick guide](https://www.purpleair.com/research/quick-guide) — channel checks, PM output variants and sensor placement cautions.
- [PurpleAir map guide](https://community.purpleair.com/t/purpleair-map-guide/90) — map cues for inside/outside classification and channels.
- [Candidate Banja Luka sensor lead](https://aqicn.org/station/validation/@52075/sr/) — third-party page mentioning Purple Air 37541; not live-verified for this project.
