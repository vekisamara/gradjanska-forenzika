# CFI-AQM-DEPLOY-001 — sanitized technical report

Date: 2026-12-29. This report excludes hostnames, addresses, usernames, access paths and runtime measurements.

## Implementation

- Python 3.11+ standard library, SQLite, user systemd service and five-minute timer.
- One request per cycle; 25-second request timeout; 2 MB response cap; TLS verification remains enabled.
- RAW response bytes are content-addressed by SHA-256 and verified after write. Attempts and errors have UTC timestamps and stable UUIDs. Normalized observations link to acquisition and payload revision.
- Three source stations and three periods are required for normalization. A schema mismatch still preserves the RAW response and records the failed validation.
- No API keys, runtime database, response archive or deployment identifiers are committed.

## Acceptance status before host installation

| ID | Status | Evidence / remaining work |
|---|---|---|
| A01 | PASS | Owner authorized the dedicated second HP laptop; private preflight confirmed Linux, resources, synchronized clock and outbound HTTPS. |
| A02 | PASS | Live HTTPS GET returned HTTP 200, `ok=true`, Borik/Centar/Paprikovac and 3 × 14 cells. Observed times retained as source text; licence/reuse terms remain unverified. |
| A03 | PASS | Implemented content-addressed RAW and SHA-256 post-write verifier, UTC attempt metadata and append-only event records. Unit tamper test passes. |
| A04 | PARTIAL | Synthetic tests cover periods, Cyrillic, NULL/zero, schema, duplicate/correction, JSON and HTTP errors, hashes. DST ambiguity/nonexistent local times and IO write failure are tested. |
| A05 | PASS | Repeated payload creates separate acquisition links without duplicate normalized revisions; changed payload creates a preserved revision. |
| A06 | PARTIAL | Five-minute user timer is defined; actual scheduler execution and lingering remain to verify/enable. |
| A07 | NOT TESTED | No scheduled cycles have run yet. |
| A08 | PARTIAL | CLI status, CSV export, logs via journal and hash verifier implemented. Stale-data and disk-capacity alerts are not implemented. |
| A09 | PASS | No public port or existing service changed. Project units are user-scoped. |
| A10 | IN PROGRESS | Sanitized code, tests and docs prepared on `dev/cfi-aqm-001`; push and PR pending. |
| A11 | NOT TESTED | Requires 24-hour and seven-day observation. |
| A12 | NOT TESTED | P1/P2 sources have not been checked for current access, coverage and licence. |

## Test evidence

`python3 -m unittest discover -s tests -v`: 8 tests passed. These tests use only the synthetic fixture and mocks; no network calls are made by the unit suite.

## Operational follow-up

Enable user lingering for the dedicated account using an authorized administrator, then verify timer activation outside the login session. After deployment record two separate acquisition IDs and at least one systemd-triggered run, inspect source freshness and station/period counts, and run the verifier. Perform coverage reviews after 24 hours and seven days. Keep all runtime artifacts private.
