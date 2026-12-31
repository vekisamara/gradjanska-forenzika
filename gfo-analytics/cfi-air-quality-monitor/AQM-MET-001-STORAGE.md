# AQM-MET-001 independent reference storage specification

## Isolation and provenance

Use a dedicated reference root (proposed: `/var/lib/cfi-aqm-meteo/`) and database (`reference.sqlite3`) under a future separately reviewed service identity. Do not place any reference rows in the municipal evidence DB, municipal RAW tree, or municipal analytics snapshot. This phase does not create production paths or services.

For each HTTP response:

1. Write and fsync a private pending journal with exact response bytes and request/response metadata.
2. Retain exact response bytes in a content-addressed `raw/<sha256[0:2]>/<sha256>.json` tree using the existing atomic RAW helper, then re-hash the published file.
3. Insert request/response provenance and parsed report revisions in one FULL-synchronous SQLite transaction. Provenance includes source ID, adapter version, acquisition UUID, request URL/parameters (never secrets), request/completion UTC, status, content type, byte count, response SHA-256, and relative RAW path.
4. Remove the pending journal only after the SQLite commit. On startup, hash-check and replay pending exact bytes before making a new request. Failed HTTP response bodies are preserved with status/error/backoff metadata and are not parsed as observations.

The PurpleAir branch's `SourceResponse`, `SourceAdapter`, `write_raw_blob`, and provenance design are reused. METAR has no API key or paid point ledger. Its own SQLite request gate enforces a minimum interval and a conservative daily cap (prototype default: one request per 15 minutes, 96 per UTC day), with 429/Retry-After backoff. The official AWC published ceiling is 100 requests/minute; the prototype remains far below it and asks for one station and two recent hours per call. There is no automatic high-volume history backfill.

## Suggested SQLite tables

```sql
CREATE TABLE acquisition (
  acquisition_id TEXT PRIMARY KEY,
  source_id TEXT NOT NULL,
  adapter_version TEXT NOT NULL,
  request_url TEXT NOT NULL,
  requested_at_utc TEXT NOT NULL,
  completed_at_utc TEXT NOT NULL,
  http_status INTEGER,
  content_type TEXT,
  byte_count INTEGER NOT NULL,
  sha256 TEXT,
  raw_path TEXT,
  validation_status TEXT NOT NULL,
  error_kind TEXT,
  error_detail TEXT
);
CREATE TABLE metar_report (
  report_id INTEGER PRIMARY KEY,
  acquisition_id TEXT NOT NULL REFERENCES acquisition(acquisition_id),
  station_id TEXT NOT NULL,
  observation_epoch INTEGER NOT NULL,
  observation_time_utc TEXT NOT NULL,
  report_time_raw TEXT,
  receipt_time_raw TEXT,
  raw_report TEXT NOT NULL,
  raw_report_sha256 TEXT NOT NULL,
  corrected_report INTEGER NOT NULL DEFAULT 0,
  UNIQUE(station_id, observation_epoch, raw_report_sha256)
);
CREATE TABLE metar_value (
  report_id INTEGER NOT NULL REFERENCES metar_report(report_id),
  field TEXT NOT NULL,
  raw_value TEXT,
  numeric_value REAL,
  unit TEXT,
  derivation TEXT,
  quality_flags_json TEXT NOT NULL,
  PRIMARY KEY(report_id, field)
);
CREATE TABLE reference_station (
  source_id TEXT NOT NULL,
  station_id TEXT NOT NULL,
  latitude REAL,
  longitude REAL,
  elevation_m REAL,
  station_type TEXT NOT NULL,
  metadata_source TEXT NOT NULL,
  verified_at_utc TEXT NOT NULL,
  PRIMARY KEY(source_id, station_id, verified_at_utc)
);
```

The composite observation key collapses an identical METAR report repeated in later API responses. A corrected report at the same observation time has a different report digest and remains as a separate revision. Analysis may select the corrected revision only through an explicit rule; it must not destroy earlier report evidence. Do not treat `receiptTime` or API acquisition time as the observation timestamp.

## METAR source field contract in the prototype

| API field | Stored meaning | Unit / treatment |
|---|---|---|
| `obsTime` | Actual reported observation time | Original Unix epoch plus normalized UTC |
| `reportTime`, `receiptTime` | API report and receipt timestamps | Raw source strings; separately stored |
| `temp` | METAR ambient air temperature | °C, source value unchanged |
| `dewp` | METAR dew-point temperature | °C, source value unchanged |
| `wspd`, `wgst` | Reported wind and gust | knots; source values unchanged |
| `wdir` | Wind direction from | degrees referenced to true north per METAR convention; preserve `VRB` raw and numeric NULL |
| `altim` | METAR altimeter/QNH setting | API schema says hPa; store source value as-is. This is not automatically the same as station pressure |
| Derived RH | Magnus approximation from `temp` and `dewp` | Percent; formula/inputs flagged and kept separate from observed fields |

Derived relative humidity uses `a=17.625`, `b=243.04 °C`: `RH=100 exp(a Td/(b+Td) - a T/(b+T))`, then constrained to 0–100% for physical presentation. Preserve both inputs and the unrounded derived number. No other derived values are created by the adapter. Explicit knots-to-m/s conversion, if later requested, is `knots × 0.514444`; raw knots stay intact.

## LQBK station metadata

The current official Bosnia and Herzegovina AIP lists LQBK ARP `44°56′29.03″N 017°17′50.91″E`, elevation 401 ft (about 122.2 m), and 18 km bearing 022° from Banja Luka railway station. Source: [AIP AD 2.2](https://eaip.bhansa.gov.ba/2026-04-16-AIRAC/html/eAIP/LQ-AD-2.LQBK-en-GB.html). Classify it as an aerodrome terminal observation station. Do not claim its measurement garden height, instrument make, exposure, or automation status without station-specific evidence. If a METAR contains the `AUTO` modifier, retain that flag; absence of `AUTO` is not proof of manual observation.

## Access and analytics

The evidence DB and RAW reference tree remain owner-only. The future comparison process should read the separate reference and municipal analytics stores read-only, and publish only derived comparison rows to another analytics layer after review. Grafana should receive read-only access to that derived layer, never to municipal source DBs or source RAW directories.
