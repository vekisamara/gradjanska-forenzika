# PurpleAir response provenance specification v0.1

**Status:** prototype specification; no live API response has been collected.

## 1. Acquisition envelope

Each HTTP attempt is represented by one acquisition record, including failures. The record contains:

| Field | Meaning |
|---|---|
| `acquisition_id` | New UUID for each attempt; never reused for a repeated response. |
| `source_id` | Constant `purpleair`, distinct from municipal `bl-city-blaq`. |
| `endpoint` | API route without authorization material. |
| `request_params` | Sensor IDs and exact selected fields, in request order. No API key, private sensor read key, cookie, or authorization header. |
| `requested_at_utc`, `completed_at_utc` | CFI system times in UTC. |
| `http_status`, `content_type`, `byte_count` | Response metadata when available. |
| `raw_sha256` | SHA-256 over the exact response body bytes, including an empty body. |
| `raw_path` | Relative content-addressed path under the independent PurpleAir RAW root. |
| `validation_status`, `error_kind`, `retry_after_seconds` | Acquisition/parse result and source-local retry instruction. Never put credentials or unbounded response text in the error fields. |
| `adapter_version` | Parser and acquisition adapter version. |
| `budget_reservation_id`, `points_ceiling` | Separate API-use ledger reference and conservative owner-configured reservation; not claimed as provider-confirmed actual cost. |

An HTTP error body is also response evidence and is hashed and archived. A transport failure with no response body records no fabricated RAW file, but does retain the attempt/error metadata.

## 2. RAW blob publication

1. Preserve response bytes as received; do not decode, parse, normalize, or reserialize before archival.
2. Compute SHA-256 over those bytes and use `raw/<first-two-hex>/<full-sha256>.json` as the content-addressed name.
3. Create a same-directory temporary file with exclusive/no-follow flags and private mode, write all bytes, `fsync` the file, atomically link/publish without replacing an existing blob, then `fsync` the parent directory.
4. If the target already exists, rehash it and accept only an exact match. A symlink, non-file, or differing digest is an integrity failure; never overwrite it silently.
5. Keep acquisition records separate even when identical responses share one content-addressed blob.

The prototype `write_raw_blob()` follows this process for isolated tests. A future production service must additionally set directory ownership/mode and retain its own daily manifest and full archive verifier. It must not use the municipal archive or manifest namespace.

## 3. Normalized source records

Every normalized value must reference the source response through `acquisition_id` and `raw_sha256`. Preserve:

- `sensor_index` and source-namespaced identity `purpleair:<sensor_index>`;
- sensor name, exact coordinates, raw location type, and decoded `indoor_outdoor` classification;
- raw `last_seen` source value and parsed UTC timestamp, without substituting acquisition time;
- exact source field name and raw JSON value;
- parsed numeric value only when the JSON value is numeric;
- source-declared unit and any unit/quality flags;
- channel A/B identity for channel-suffixed fields;
- quality fields such as `channel_flags`, `confidence`, or other available fields, preserving the response field/value exactly.

An aggregate PurpleAir field and A/B channel fields remain separate observations. Different PM outputs (`cf_1`, `atm`, `alt`) remain separate source products. No downstream correction or unit conversion is applied in the acquisition adapter.

## 4. Integrity and audit checks

The independent archive verifier must confirm for every blob:

- regular file, no symlink, correct content-addressed filename and SHA-256;
- every acquisition reference resolves to a present blob with the same hash;
- no unreferenced blob remains outside a documented pending-write window;
- acquisition count/response status and latest acquisition time can be reported separately from latest sensor observation time;
- normalized rows carry valid foreign-key lineage to the acquisition record and raw digest.

Daily manifests, database schema, scheduled units and any Grafana copy belong to a future separately reviewed deployment task. This specification does not authorize production deployment or paid API requests.

## 5. Privacy and publication

Store API keys outside the repository and outside request metadata. Do not commit live PurpleAir responses, private sensor read keys, account identifiers, billing screenshots, credentials, or local configuration. Public sensor data still remains source-attributed and subject to current PurpleAir API terms and attribution requirements; public visibility is not blanket permission to redistribute archived bodies.
