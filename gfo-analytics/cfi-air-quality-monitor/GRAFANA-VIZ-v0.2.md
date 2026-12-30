# CFI-AQM Grafana visualization v0.2

## Scope and operating boundary

The candidate changes the sanitized analytics transform/register, the analytics pipeline coordination unit, and three provisioned dashboard definitions. It does not change the collector schema, original SQLite evidence, RAW files, manifests, acquisition service/timer, datasource permissions, listener, firewall, or account memberships. Grafana continues to read only `/var/lib/cfi-aqm-analytics/analytics.sqlite3` using the provisioned read-only/query-only datasource.

The Phase 0 audit is in [VIZ-BASELINE-v0.2.md](VIZ-BASELINE-v0.2.md). This correction is not deployed to `dva`; live runtime and authenticated Grafana checks remain **NOT ASSESSED**.

## Dashboard behavior

- Each pollutant/weather trend has a stable station series (`time`, station metric, numeric value) and is globally ordered by time then metric.
- The feed's source timestamp timezone and DST semantics are not confirmed. Trend x-axis is therefore `first_seen_utc`, visibly identified as first-seen time; no UTC source observation time or source observation age is claimed.
- The latest value panel uses valid source wall-clock labels and a deterministic sample revision tie-break. Later reacquisition of an older sample cannot make it the latest. Invalid source time is retained in diagnostics. First-seen, last-received, and source label remain separate.
- Repeated acquisition links do not multiply trend points. Distinct payload revisions remain visible. The 900-second gap marker is a display heuristic, not a verified source cadence.
- Dashboard ranges are 1h, 6h, 24h, 7d, 30d, and the custom picker. Historical diagnostics, repeat links, and coverage use the selected range. Latest tables explicitly ignore the selected range.
- Station selectors are multi-select with All. The Borik research dashboard retains one explicitly labelled fixed-Borik panel.
- Station style remains Borik orange solid, Centar blue dashed, Paprikovac green dotted.

## Measurement contract

`deploy/measurement-contract-v0.2.csv` has one entry per station/source field and records source reference, verification date, unit, averaging period, status, and restrictions. Current endpoint evidence did not establish field-level units or averaging periods, so all 42 entries remain `UNCONFIRMED`. No health thresholds, unit conversion, quantitative cross-station differences, or wind rose is enabled.

## Deployment security and rollback

No production command has been run. After explicit owner approval, stage the reviewed clean Git commit under `/root` on `dva` (all path components root-owned and not group/world writable), verify the exact commit and `deploy/viz002-payload.sha256`, then use the command in `VIZ-002-FIX01-ACCEPTANCE.md`. The script itself checks hostname, root-controlled path, repository/commit, clean worktree, payload checksums, datasource read-only URI, and active analytics timer. It creates a unique root-only integrity-checked recovery snapshot that includes the previous runner and pipeline unit; snapshots are not reused or automatically pruned.

The pipeline service and administrator deployment use the same mode-0600 lock owned by the `cfi-aqm` account in the analytics directory; Grafana cannot open or alter that coordination file. A small fixed runner holds the lock across the sequential snapshot and transform services. Deployment first completes the existing pipeline, installs the serialized unit, locks file replacement, then requests and verifies a fresh analytics generation, schema, integrity, contract row count, and file permissions before it reports candidate-file completion. It restarts Grafana only after that validation. Authenticated query/rendering still requires owner-side runtime acceptance.

Rollback requires the exact retained snapshot ID. Each recovered file or directory is staged, digest/metadata checked, then atomically replaced; dashboard directory recovery uses Linux atomic directory exchange. Ownership, group, mode, ACL/xattrs, and contents are checked. Snapshots stay available after rollback. Any restore error is reported and prevents the script from claiming successful rollback.

## Acceptance state

Repository-side query and recovery tests are listed in `ACCEPTANCE-GRAFANA-VIZ-v0.2.md`. The administrator-only preflight and non-privileged runtime procedure are in `VIZ-002-FIX01-ACCEPTANCE.md`. Authenticated Grafana datasource API execution, live panel rendering, and host integrity/timer checks remain **NOT ASSESSED**. Do not mark runtime acceptance PASS until sanitized evidence is recorded.
