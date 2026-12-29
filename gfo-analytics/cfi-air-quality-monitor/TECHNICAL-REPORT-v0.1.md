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

`python3 -m unittest discover -s tests -v`: **21 passed**. Coverage includes synthetic schema/period cases, NULL and zero, unchanged and corrected samples, malformed JSON/HTTP 429, `Retry-After` seconds and date forms, short/failed atomic writes, full archive verification, low disk, stale timestamps, daily manifest and station coverage, DST ambiguity, deployment path consistency, migration database/RAW preservation checks, and sessionless-check script syntax. Tests make no live network requests.

## Acceptance status

| ID | Status | Evidence / remaining work |
|---|---|---|
| A01 | PASS | Owner authorized the target laptop; private preflight confirmed HP/Linux, available disk, synchronized clock and outbound HTTPS. No unrelated service changes. |
| A02 | PASS | Live endpoint returned HTTP 200, `ok=true`, three expected stations and three 14-cell periods. Reuse licence remains unverified. |
| A03 | PASS | Durable atomic RAW writes, acquisition metadata, daily manifest and whole-archive verifier implemented and covered by tests. Existing runtime archive verified before hardening. |
| A04 | PASS | Sixteen synthetic unit tests pass; the suite does not use the public network. |
| A05 | PASS | Repeated payloads retain separate acquisition links; changed payloads create preserved revisions. |
| A06 | PARTIAL | Administrator reports migration to the dedicated account completed, `Linger=yes`, and both timers active. A fresh timer-triggered acquisition with no interactive service-account login session is not independently verified yet. |
| A07 | PARTIAL | At 21:00 UTC, the prior account had recorded 13 successes. Administrator reports 17 successful acquisitions after migration. The no-session cycle evidence is still pending. The source's current timestamps were stale during the last read and correctly flagged. |
| A08 | PASS | CLI/journal warnings cover low disk, stale acquisition/source data and failures/rate limits; daily manifest, coverage and whole-archive hash checks are implemented. No external notification channel is configured. |
| A09 | PASS | No public port, firewall, network, power, Academy, Tutor, or unrelated system service change. |
| A10 | PASS | Sanitized code/tests/docs remain on `dev/cfi-aqm-001`, PR #19 is open and updated by this work. |
| A11 | NOT TESTED | 24-hour and seven-day coverage periods have not elapsed. |
| A12 | NOT TESTED | Additional sources remain out of scope for this hardening task. |

## Runtime data preservation and post-upgrade check

Before deployment of this hardening release, a private timestamped SQLite backup and RAW copy were made. The copied four blobs matched source SHA-256 hashes and the old verifier passed against the copied database. The pre-upgrade database had five acquisition rows, 18 sample revisions, 252 observations, 45 sample-acquisition links and five event rows. At 21:00 UTC it had 13 acquisition rows, 36 revisions, 504 observations, 117 sample-acquisition links and 13 events. All ten RAW blobs passed the full archive verifier. The current UTC-day manifest is marked `in_progress` and covers 13 attempts and ten RAW blobs. The scheduled 00:15 UTC job finalizes the previous UTC day after midnight. No existing data was removed or rewritten. Schema initialization adds only the source rate-limit control table.

## Administrator migration and sessionless verification

The administrator reports that the dedicated account was provisioned, `Linger=yes` is set, 17 acquisitions succeeded, and 13/13 RAW blobs verified. This execution identity cannot access the protected service-account home or user bus and has no noninteractive sudo access. `deploy/verify_migration.py` performs a read-only old/new SQLite row-preservation and RAW SHA-256 subset comparison. `deploy/verify_sessionless.sh` checks that the timer advances and a successful acquisition completes during a six-minute period with no interactive service-account login session. Both helpers are covered by automated tests, but neither has yet been run against the production paths. No sudo rights were granted to the service account.

## 24-hour and seven-day coverage review

Start the clock after a verified timer acquisition under the dedicated account during a period with no interactive account session. At +24 hours and +7 days inspect the status, complete RAW verifier, user timer/journal, completed daily manifests, per-station/per-period acquisition links, distinct source timestamps, stale warnings and free disk. Five-minute cadence gives 288 planned timer firings per complete day and 2016 per seven complete days; actual counts must account for outages and maintenance. Both follow-up periods remain NOT TESTED.
