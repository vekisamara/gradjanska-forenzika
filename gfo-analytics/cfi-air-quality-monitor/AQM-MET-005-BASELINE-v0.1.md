# AQM-MET-005 — RHMZRS Banja Luka Reference Integration

**Status:** isolated adapter and synthetic-test candidate; live collection disabled  
**Research date:** 2026-12-31  
**Source identity:** `rhmzrs-automatic-meteorology`  
**Candidate station:** `0000051115` (public feed name `Бања Лука`)  
**Production status:** not installed; no automatic acquisition or deployment authorized

## MET-004 closure

Owner visual acceptance of FIX03 payload `4d73aa1c64a495bb97b9307b82b5397e36946b00` is recorded in `AQM-MET-004-ACCEPTANCE.md`: the screenshot at approximately 20:06 CET showed `180° S`, `NOT REPORTED`, the accepted layout and the expected other latest LQBK values. The owner-reported branch protection bypass is recorded there as a governance deviation. No protection setting was changed.

## Purpose and isolation

RHMZRS is treated as a separate reference source. Its records use source namespace `rhmzrs-automatic-meteorology:0000051115`; they must not be aliased to municipal air-quality stations or to the LQBK METAR station. This prototype does not compare RHMZRS with METAR or municipal values, change measurement contracts, or write to any existing database, RAW archive, manifest, service, timer or dashboard.

`RHMZRSAdapter` implements the existing source-adapter protocol. It defaults to `live_authorized=False`, preserves full response bytes in `SourceResponse`, exposes acquisition metadata and computes observation-revision identities. `RHMZRSRequestGate` is independent and persistent. The parser only consumes the selected station row from the public all-stations feed; raw acquisition bytes remain the evidence object.

## Official source verification

Read-only inspection on 2026-12-31 confirmed:

| Item | Observed evidence | Assessment |
|---|---|---|
| Public interface | The official [current data page](https://www.rhmzrs.com/page/meteorologija-aktuelni-podaci) has separate synoptic and automatic station tables. Its page JavaScript loads `/data/feeds/meteo/meteo.json` and uses `station_id` to link automatic station detail pages. | Direct interface evidence; feed is publicly reachable without credentials during this inspection. |
| JSON endpoint | `https://www.rhmzrs.com/data/feeds/meteo/meteo.json`, HTTP 200, JSON array with 49 rows in the inspected response. The response SHA-256 was `b2ef4ca46cadce32dafd06907a5892a34bda97ce5c70e9b5b0682df4f93af324` (26,180 bytes). This is a research-interface fingerprint, not a stored acquisition or an enduring body archive. | Direct interface evidence, one response only. |
| Candidate identity | Feed row `station_id=0000051115`, `Станица=Бања Лука`, `Lat=44.79375`, `Lon=17.20577`. | Direct feed evidence for the returned row/name/coordinates. Operator confirmation of station identifier stability and physical site metadata remains pending. |
| Classification | The candidate appears in the page's automatic-station table/feed. | Automatic-table classification is confirmed by the interface; instrument type, siting class and sensor exposure are not described there. |
| Available live fields | The inspected row contains `Вријеме`, `Температура Ваздуха`, `Влажност Ваздуха`, `Притисак`, `Брзина Вјетра`, `Смјер Вјетра`, `Падавине`, `Максимални удар Вјетра`, `Lat`, `Lon`, and station identity. | Direct interface evidence; individual contracts are in `AQM-MET-005-SOURCE-CONTRACT.csv`. |
| Published units | The page labels air temperature °C, relative humidity %, pressure hPa, wind speed m/s, maximum gust m/s and precipitation mm. | Unit labels confirmed by the public table. This does not confirm sensor height, pressure reference or averaging interval. |
| Missing markers | Page legend says `*` means “data is not measured” and `-` means “no data”. | Confirmed for the public page display. API treatment of JSON null, blank strings and other invalid values is not documented; parser retains those raw forms distinctly. |
| Timestamp | Feed uses a string such as `YYYY-MM-DDTHH:MM:SS` without an offset. The reviewed page defines UTC and SEV in explanatory notes for specified synoptic/precipitation/min/max products, but does not establish the automatic-feed `Вријеме` timezone. The page's browser script constructs a JavaScript `Date` from the string for display, which is not proof of source timezone. | Preserve the source string. Timezone and daylight-saving interpretation remain UNCONFIRMED; no UTC conversion occurs for a naive timestamp. |
| Update cadence / historical data | No source-published refresh interval, freshness guarantee, revision retention policy or documented history endpoint was established by the reviewed interface. | NOT ASSESSED / operator confirmation required. One 49-row snapshot cannot establish a cadence. |
| Pressure reference | The field is named `Притисак` and labelled hPa. The interface does not say whether it is station pressure or sea-level-reduced pressure. | UNCONFIRMED; do not equate with METAR altimeter setting or convert. |
| Access and reuse | Feed and page were publicly reachable; `robots.txt` did not disallow crawling. No explicit feed-specific automated-access, retention, republication or reuse license was located in the reviewed pages. | Public accessibility is not reuse authorization. Obtain written operator guidance before production collection or republication. |

The endpoint was retrieved for source-contract validation only. The inspected live response was not put in the repository or connected to a production store. Tests use only `fixtures/rhmzrs/meteo.synthetic.json`.

## Source contract and unresolved metadata

`AQM-MET-005-SOURCE-CONTRACT.csv` separates feed key, published unit, semantic status, missing marker and evidence. Confirmed unit labels do not imply confirmed measurement height, exposure, averaging, pressure reference or direction convention. The adapter preserves cardinal direction text without converting it to degrees. Pressure is retained as a generic hPa value with its reference unresolved. It is kept distinct from station-pressure claims, sea-level pressure and the METAR altimeter setting.

The feed exposes source timestamps as raw strings. Naive timestamps are also parsed as naive calendar fields only; `source_time_utc` stays null. Acquisition request/completion timestamps remain UTC in `SourceResponse` and provenance and are never substituted for observation time.

Deduplication key is `(source_id, station_id, source_time_raw, revision_sha256)`. Exact duplicate rows within one response collapse. Different content at the same station and source timestamp remains a distinct correction/revision. Full response SHA-256 and content-addressed RAW publication are separate from per-row revision hashes.

## Rate and failure controls

There is no source-published rate limit in the reviewed material. The proposed prototype defaults are therefore conservative local policy, not a claim about RHMZRS requirements: 15-minute minimum interval, at most 96 requests per UTC day, and persistent exponential backoff from 30 seconds up to one hour, honoring a larger HTTP `Retry-After`. Values can be changed by an owner-reviewed config. A reservation is made before a request; failures are not immediately retried. Live access remains disabled unless a caller explicitly enables it.

## Evidence store and analytics publication proposal

If separately approved, use a new root such as `/var/lib/cfi-aqm-rhmzrs/`, owned by a dedicated RHMZRS service identity. Do not reuse `/var/lib/cfi-aqm-meteo`, `/var/lib/cfi-aqm-meteo-analytics`, the municipal store, or their identities. Proposed layout:

```text
/var/lib/cfi-aqm-rhmzrs/
  raw/sha256/<first-two>/<full-sha256>.json
  reference.sqlite3
  request-gate.sqlite3
  pending/
```

Proposed evidence tables are `acquisition` (request URL, request/completion UTC, HTTP metadata, exact-response SHA, byte count, RAW relative path, validation/error status), `station_observation_revision` (source/station IDs, raw source timestamp, optional parsed-naive timestamp, revision hash, raw row JSON, coordinates and first-seen/acquisition foreign key), and `measurement` (revision key, source field, raw value, parsed numeric value, published unit, unit status, semantics status and quality/missing marker). Identical repeats link to existing revisions and acquisition events; changed rows at the same timestamp add a revision. RAW must be fsynced and atomically published before a SQLite transaction references it. Pending acquisition journaling and an integrity verifier should be part of a future production runner. This database and runner are proposals, not implemented production components in this change.

Publish a separate sanitized analytics database by SQLite Backup API from the independent RHMZRS evidence DB, validate `integrity_check`, and atomically replace the read-only snapshot. Grafana should receive read-only access only to the analytics snapshot. It must have no path access to source RAW, request gate or evidence database. A synchronization account and Grafana account must remain separate. No systemd service/timer or production deployment is proposed as active here.

The detailed owner-gated sequence and rollback boundary are in `AQM-MET-005-DEPLOYMENT-PROPOSAL.md`.

## Grafana dashboard proposal

Proposal is in `AQM-MET-005-GRAFANA-PROPOSAL.md`. Use a dedicated datasource UID and dashboard, visually aligned with the accepted MET-004 card/grid style while keeping RHMZRS clearly source-labelled. Before timezone confirmation, show `Вријеме` as the exact source timestamp string in a table/stat text field and do not place it on a UTC time axis. Show generic pressure as “pressure (hPa; reference unconfirmed)”. Keep derived values and cross-source comparisons out of scope.

## Operator confirmation required

Before any live service, request a written response from RHMZRS on:

1. Whether automated periodic GETs to the JSON feed are permitted, recommended interval and request/rate limits.
2. Whether the JSON feed and responses may be retained as evidence, and whether transformed values/screenshots may be republished in a civic-research dashboard; required attribution or other reuse conditions.
3. Whether `0000051115` is the stable identifier for the intended Banja Luka site, the station's official class, exact coordinates/elevation and any relocation history.
4. The timezone and daylight-saving semantics of `Вријеме` (including whether it is UTC, CET/CEST, or another standard), and whether the same meaning applies all year.
5. The meaning of `Притисак`: station-level pressure, sea-level pressure, another reduction, or a differently defined parameter.
6. Wind direction convention (from/to, true/magnetic/grid reference), calm/variable conventions, wind speed averaging interval/height and gust averaging period.
7. Temperature/RH sensor height, shielding/exposure, averaging/update behavior and quality-control flags.
8. Meaning of null/empty/unrecognized fields, whether feed updates can correct historical rows, and whether a history endpoint exists.

Until those answers arrive, unconfirmed semantics stay visible and no cross-source statistical comparison is emitted. Cross-source analysis is deferred to AQM-MET-006.

## Validation and status

Focused tests use a synthetic fixture only and cover disabled-live behavior, station mapping/coordinates, source-time preservation, numeric and missing sentinels, deduplication/corrections, exact RAW bytes/SHA-256/acquisition metadata, feed request serialization, persistent rate/backoff gating and malformed/wrong-source rejection. No RHMZRS acquisition is enabled in the adapter by default. Production access, historical availability, server rendering and permission/reuse approval are NOT ASSESSED.

Implementation payload commit: `a1ce47cecea674828097f349874de6fe4ef58a61`. `deploy/met005-source-payload.sha256` records the review candidate source/documentation files. Review status: submitted for review against `dev/cfi-aqm-met-004`; not merged. This branch is not a deployment approval.

## Sources

- [RHMZRS current meteorological data page](https://www.rhmzrs.com/page/meteorologija-aktuelni-podaci)
- [RHMZRS JSON feed](https://www.rhmzrs.com/data/feeds/meteo/meteo.json)
- [RHMZRS page script referenced by the data page](https://www.rhmzrs.com/js/meteo-current-data.js)
- [RHMZRS contact page](https://www.rhmzrs.com/kontakt)
