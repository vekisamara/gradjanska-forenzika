# AQM-MET-001 independent meteorological reference baseline v0.1

Assessment date: 2026-12-31
Development branch: `dev/cfi-aqm-met-001`
Production deployment: none
Live METAR adapter request from this prototype: none

## Scope and source separation

This prototype reuses the isolated `cfi_aqm_sources` protocol, request/response envelope, source identity and content-addressed atomic RAW helper from AQM-003A PurpleAir work. The PurpleAir adapter prototype and its synthetic-only tests are included as the reusable source-adapter foundation on this branch. `MetarAdapter` is an independent provider adapter. Its default is `live_authorized=False`; tests use only a synthetic fixture. No source writes to the municipal collector DB, RAW tree, manifests, timers, analytics DB, or production Grafana.

The proposed source namespace is `aviationweather-metar:LQBK`. RHMZRS's official Banja Luka feed is a separate potential measured reference (`rhmzrs-meteo:<station_id>`); it is not collapsed into LQBK. Open-Meteo gets a separate model/reanalysis namespace and is not an observed station.

## AviationWeather.gov METAR API

The official AWC API is public, needs no key, offers worldwide terminal METAR observations, and supports JSON. Its current API page says requests are limited to 100/minute, results to 400 entries, and encourages scoped/frequentity-conscious queries and cached bulk feeds. Official METAR data are available through the prior 30 days; the adapter's conservative live request asks for only the latest two hours at one configured station. The request gate defaults to 15 minutes and 96 calls per UTC day, then honors `Retry-After`/local backoff. There is no paid access configured.

The current official OpenAPI schema states:

| Field | API meaning / unit | Adapter treatment |
|---|---|---|
| `obsTime` | UNIX timestamp | Preserve raw epoch; normalize to UTC ISO |
| `reportTime`, `receiptTime` | report creation / API receipt time | Preserve raw strings separately from observation time |
| `temp` | temperature in °C | Store unchanged as ambient air temperature reported by METAR |
| `dewp` | dew point in °C | Store unchanged |
| `wspd`, `wgst` | speed/gust in knots | Preserve original; no automatic conversion |
| `wdir` | degrees or `VRB` | Preserve raw token; numeric direction may be NULL for `VRB` |
| `altim` | altimeter setting in hPa | Preserve API value and the raw report; do not call it station pressure |
| `rawOb` | exact coded METAR report | Preserve the text within the exact response RAW blob |

AWC product information says METAR temperature is ambient air temperature; timestamp is report/observation UTC; wind indicates the direction **from** which it blows, reported relative to true north, and direction/speed are averaged over two minutes. Wind speed is coded in knots. These are METAR semantics, not evidence of matching municipal sensor exposure or averaging. A `COR` report at an existing observation time remains a separate report revision. `AUTO` is retained when present; its absence does not prove manual observation.

The adapter derives RH from temperature/dew point using the Magnus approximation (`a=17.625`, `b=243.04 °C`). It marks the result derived and retains the two inputs. There is no humidity measurement in the METAR body. Wind conversion to m/s is explicit only (`×0.514444`) and raw knots remain. No pressure conversion or municipal correction occurs.

LQBK is an airport terminal observation reference, not the reference truth for all urban sites. The current Bosnia and Herzegovina AIP lists ARP 44°56′29.03″N, 017°17′50.91″E, elevation 401 ft (about 122.2 m), and 18 km / 022° from Banja Luka railway station. The AIP does not establish measurement-garden height/exposure or an instrument model in the checked section.

## RHMZ Republike Srpske assessment

The official RHMZRS page publishes separate synoptic and automatic-station tables. Its current page's JavaScript loads `/data/feeds/meteo/meteo.json`; the feed contains a stable `station_id`, station label, unoffset `Вријеме`, temperature, relative humidity, pressure, wind speed/direction, gust, precipitation, and latitude/longitude. The official page labels temperature °C, humidity %, pressure hPa, wind m/s and the source states the measurements are publicly available in real time. It also warns automatically generated data may contain errors and should be used cautiously.

One read-only inspection on 2026-12-31 returned station `0000051115`, `Бања Лука`, with timestamp `2026-12-31T15:00:00`, temperature 15.5, RH 52, pressure 988.9, wind 1.8, direction `SSE`, at 44.79375, 17.20577. This is a source-interface snapshot, not a long-term validation. Its timestamp has no offset; the page documents UTC/CET in other climate-data notes but does not explicitly bind this live feed's timestamps. The current JSON had no elevation field. The older remembered `/feeds/json-trenutni-meteo-podaci.json` URL returned 404; it is not used. Current site feed rate limits, redistribution licence, stable schema/version policy, and exact timestamp semantics were not found. Do not start continuous RHMZ collection until the operator's reuse/rate/timestamp terms are confirmed.

The official RHMZ news release says 10 modern automatic meteorological stations were installed, including Banja Luka, and lists temperature, humidity, pressure, wind, radiation and precipitation as measured variables. No station-specific calibration metadata or averaging periods were located in reviewed public material. The feed is a valuable closer urban reference candidate but needs written metadata before validated error metrics.

## Open-Meteo (separate model reference)

Open-Meteo's Historical Weather API is based on reanalysis/model products, including ERA5 and ERA5-Land, and returns spatially gridded values. Forecast endpoints combine model output. These are not observations from a Banja Luka instrument. Use it only as a separately labelled, model-based plausibility/reference series, with product name, grid resolution, cell/elevation treatment, averaging window and retrieval time retained. Do not mix model values into station-observation metrics without a separate validation design. Open-Meteo documents CC BY 4.0 attribution for its data and publishes free/paid plans and usage limits; any future production use should re-check current terms/limits and remain owner-approved. No Open-Meteo request was made for this prototype.

## Storage and comparison

`AQM-MET-001-STORAGE.md` specifies separate RAW/provenance and SQLite tables. Identical repeated reports are deduplicated by station, observation epoch, and coded-report SHA-256; corrections remain preserved. `meteo_compare.py` uses a one-to-one nearest timestamp join, no interpolation, and emits no bias/MAE/RMSE/correlation until explicit gates confirm field semantics, unit compatibility, averaging-period compatibility, timestamp semantics, and location comparability. It requires multiple aligned pairs; day/night means have an additional minimum per-segment sample count.

Municipal values are always separate from reference values. A missing unit, timestamp offset, quality token, or variable wind direction is not filled in. No measurement contract is promoted.

## Owner deployment procedure (proposal; no deployment)

1. Confirm intended LQBK and RHMZ station records, source terms, polling cadence, source timestamps and locations with the data providers.
2. Review the isolated reference root, database owner/permissions, retention, backup and read-only analytic access.
3. Owner authorizes a bounded acceptance trial. Only then install a separate reference runner/identity and schedule; do not change municipal units, database, manifests, dashboards, or timers.
4. Verify raw payload SHA-256, dedup/correction behavior, request cap/backoff, timestamp alignment and record completeness.
5. Keep comparison metrics gated until written field-contract/time/location comparability evidence is recorded.
6. A later, separate approval may add the read-only comparison data source and dashboard proposal. No public ports or production service changes are implied.

## Sources

- [AviationWeather.gov Data API](https://aviationweather.gov/data/api/) — public API, products, request limits, max results and cache guidance.
- [AviationWeather.gov OpenAPI schema](https://aviationweather.gov/data/schema/openapi.yaml) — METAR JSON fields and units.
- [AWC METAR product info](https://aviationweather.gov/help/data/) — METAR semantics, UTC report times, wind averaging/reference and temperature/dewpoint meanings.
- [BH AIP, LQBK AD 2.2](https://eaip.bhansa.gov.ba/2026-04-16-AIRAC/html/eAIP/LQ-AD-2.LQBK-en-GB.html) — airport coordinates, elevation and city reference distance.
- [RHMZRS current meteorological data](https://www.rhmzrs.com/page/meteorologija-aktuelni-podaci) and [its automatic-station deployment note](https://www.rhmzrs.com/post/2353).
- [Open-Meteo Historical Weather API](https://open-meteo.com/en/docs/historical-weather-api), [terms](https://open-meteo.com/en/terms), and [pricing/limits](https://open-meteo.com/en/pricing).
