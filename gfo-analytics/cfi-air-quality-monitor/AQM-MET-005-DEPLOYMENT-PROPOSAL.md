# AQM-MET-005 — Isolated deployment proposal

**State:** design only; no production deployment is authorized by this document.

## Preconditions

Do not schedule production acquisition until the owner records written RHMZRS answers on automated access/reuse, rate guidance, station identity/site metadata, timestamp zone, pressure reference and wind semantics. Owner authorization is separately required for the first live request and for any persistent trial. No extension or modification of MET-003 is implied.

## Proposed isolated layout

- Dedicated system account: proposed `cfi-rhmzrs`; system/no interactive login, no sudo.
- Root-owned application and config, for example `/opt/cfi-aqm-rhmzrs` and `/etc/cfi-aqm-rhmzrs/config.json`.
- Evidence root only writable by the new service account: `/var/lib/cfi-aqm-rhmzrs`.
- Keep existing `cfi-meteo`, MET-003 directories, databases, services and timers untouched.
- Config live flag defaults false; selected station IDs, request interval, daily cap and backoff are explicit fields.
- Proposed default local guard: 900 seconds and 96 requests per UTC day. This is a CFI safety limit, not an RHMZRS-published limit. Honor HTTP `Retry-After` and use source-local exponential backoff.

## Controlled activation sequence

1. Review the source-contract answers and select a bounded trial duration, request cadence and retention/access policy.
2. Pin the reviewed implementation commit and verify `deploy/met005-source-payload.sha256` from a clean checkout.
3. Install only the isolated adapter/runner/config and a proposed dedicated systemd service/timer. Keep the unit files disabled until written owner approval.
4. Verify owner/root ownership of code/config, service account write access only to the new reference root, no Grafana access to evidence storage, and no path overlap with existing CFI stores.
5. Perform a single owner-authorized request; verify exact response bytes, response SHA-256, acquisition record, station/revision parsing and SQLite integrity before any timer activation.
6. If separately approved, enable only the new timer for the bounded trial and report requests, successes/failures, unique observation revisions, RAW digests, source timestamps and acquisition UTC coverage.
7. Publish analytics separately using SQLite Backup API snapshots. Provision a dedicated read-only datasource and the proposed dashboard only after snapshot integrity and access isolation are accepted.

No command in this proposal has been executed on `dva`. There is no MET-005 production unit file, account, database, analytics copy, datasource or dashboard in this implementation.

## Stop and rollback

For a future approved trial, stop/disable only the MET-005 timer and service. Preserve the MET-005 evidence root, request gate, RAW objects, database and manifests for review. A rollback may remove only MET-005 application/config/systemd and Grafana provisioning after backups and owner review. Do not delete evidence automatically and do not change MET-003, METAR, municipal collector, existing analytics or existing dashboard state. Verify existing timer states before and after.
