# CFI-AQM-DEPLOY-002 — sanitized technical report

Date: 2026-12-29. This public report omits host identifiers, account names, addresses, and private paths. Runtime measurements and the RAW archive remain outside Git.

## Hardening implementation

- Repository checkout, nested project package, venv, and data paths are now explicitly distinguished in deployment instructions and both systemd units.
- RAW responses are written to a private same-directory temporary file using a complete-write loop, file `fsync`, atomic no-overwrite publication, and directory `fsync`. A write failure removes the temporary file and cannot expose a partial content-addressed `.json` file.
- Archive verification checks every RAW JSON blob, its SHA-256-derived path, database references, and missing, modified, or unreferenced blobs.
- Status reports disk space (warning threshold: below 1 GiB or 5%), acquisition age, source measurement age, last acquisition failures and failure streak. Collection pauses before making a request when the low-disk threshold is reached.
- HTTP 429 honours `Retry-After` seconds or HTTP date. Missing/invalid guidance falls back to a five-minute cooldown. Deferred attempts are recorded; collector and timer do not retry aggressively.
- A daily UTC maintenance timer creates a SHA-256 manifest for that day's attempts and the complete RAW inventory, writes station/period coverage counts and first/last source timestamps, then runs integrity and status checks into the user journal.
- The collector has a nonblocking lock to prevent overlap between manual and timer invocations.

## Test results

`python3 -m unittest discover -s tests -v`: **18 passed**. Coverage includes synthetic schema/period cases, NULL and zero, unchanged and corrected samples, malformed JSON/HTTP 429, `Retry-After` seconds and date forms, short/failed atomic writes, full archive verification, low disk, stale timestamps, daily manifest and station coverage, DST ambiguity, and deployment path consistency. Tests make no live network requests.

## Acceptance status

| ID | Status | Evidence / remaining work |
|---|---|---|
| A01 | PASS | Owner authorized the target laptop; private preflight confirmed HP/Linux, available disk, synchronized clock and outbound HTTPS. No unrelated service changes. |
| A02 | PASS | Live endpoint returned HTTP 200, `ok=true`, three expected stations and three 14-cell periods. Reuse licence remains unverified. |
| A03 | PASS | Durable atomic RAW writes, acquisition metadata, daily manifest and whole-archive verifier implemented and covered by tests. Existing runtime archive verified before hardening. |
| A04 | PASS | Sixteen synthetic unit tests pass; the suite does not use the public network. |
| A05 | PASS | Repeated payloads retain separate acquisition links; changed payloads create preserved revisions. |
| A06 | PARTIAL | The dedicated service account exists and `Linger=yes` is confirmed. Collector/data migration to that account and the no-login-session timer test remain pending administrator file access; the current timers remain active under the prior user account. |
| A07 | PARTIAL | At 20:55 UTC, 12 total actual acquisitions had succeeded, including seven since hardening and repeated timer-triggered cycles. Each valid cycle returned three stations and nine period records. Current source timestamps remained 21:05–21:06 local and were correctly flagged stale. |
| A08 | PASS | CLI/journal warnings cover low disk, stale acquisition/source data and failures/rate limits; daily manifest, coverage and whole-archive hash checks are implemented. No external notification channel is configured. |
| A09 | PASS | No public port, firewall, network, power, Academy, Tutor, or unrelated system service change. |
| A10 | PASS | Sanitized code/tests/docs remain on `dev/cfi-aqm-001`, PR #19 is open and updated by this work. |
| A11 | NOT TESTED | 24-hour and seven-day coverage periods have not elapsed. |
| A12 | NOT TESTED | Additional sources remain out of scope for this hardening task. |

## Runtime data preservation and post-upgrade check

Before deployment of this hardening release, a private timestamped SQLite backup and RAW copy were made. The copied four blobs matched source SHA-256 hashes and the old verifier passed against the copied database. The pre-upgrade database had five acquisition rows, 18 sample revisions, 252 observations, 45 sample-acquisition links and five event rows. At the latest recorded check it had 12 acquisition rows, 33 revisions, 462 observations, 108 sample-acquisition links and 12 events. All nine RAW blobs passed the full archive verifier. The current UTC-day manifest is marked `in_progress` and, when refreshed, covered 12 attempts and nine RAW blobs. The scheduled 00:15 UTC job finalizes the previous UTC day after midnight. No existing data was removed or rewritten. Schema initialization adds only the source rate-limit control table.

## Administrator migration and sessionless verification

The approved dedicated account exists and lingering is enabled. The current execution identity cannot read or write that account's private home and has no noninteractive sudo access, so the collector has not yet been migrated. The sanitized migration procedure is in `DEPLOYMENT-v0.1.md`; it copies the existing data, leaves the source intact, and does not grant sudo rights to the service account. Once the administrator runs it, compare the copied DB counts and archive hashes, then wait at least five minutes with no service-account login session and verify a new acquisition and the timer's last trigger. This sessionless check is still pending.
