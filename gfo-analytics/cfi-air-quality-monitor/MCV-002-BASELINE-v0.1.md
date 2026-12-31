# MCV-002 empirical data quality baseline v0.1

Assessment date: 2026-12-31
Branch: `dev/cfi-aqm-viz-003`
Scope: sanitized read-only analytics history and visual acceptance record

## Baseline state

The accepted VIZ-003 FIX01 dashboard has been visually reviewed by the owner using screenshots. The owner confirms successful provisioning, visible `NOT ASSESSED` methodology states, all 18 numeric station cards, detailed evidence tables, and methodological notices. This is a PASS only for those screenshot-observed presentation criteria; other runtime criteria remain unassessed.

The production analytical database is `/var/lib/cfi-aqm-analytics/analytics.sqlite3`. It is a derived, sanitized SQLite snapshot containing acquisition metadata, sample revisions, observations, sample-to-acquisition links, monitor status, and the measurement-contract register. The evidence database, RAW archive, manifests, collector, and timers are outside this task's read/write boundary.

The environment available for this development task does not have permission to read the production analytics DB. Non-interactive privilege escalation to `cfi-aqm` requires the computer owner's administrator authentication. No data read, access-control change, production command, or production service operation was performed. Consequently, accumulated-history measurements in this package are explicitly **NOT ASSESSED** until the owner runs the read-only command below and privately reviews its aggregate JSON output.

## Audit design

`deploy/mcv002_data_quality_audit.py` opens the specified analytics file with SQLite URI `mode=ro`, sets `query_only=ON`, and runs `integrity_check`. It emits aggregate values only. It does not print individual observations, raw timestamp labels, payload digests, sample IDs, acquisition IDs, or file paths other than the requested DB argument. It invokes the existing MCV-001 timestamp audit against the same snapshot.

Statistics are grouped by station, parser field, and the source feed's `current`, `previous_hour`, and `previous_day` slot labels. Reacquired revisions for one station/slot/source timestamp are collapsed to the latest `first_seen_utc`/sample ID before value distributions and sequential repeats are calculated. This prevents repeated polling of the same source timestamp from being treated as additional source observations. Source-label intervals use the stored local-wall ordering field and are not timezone-normalized.

Potential outliers use exploratory IQR fences and modified-z candidates only. They are not data rejection rules. Cross-station correlations and differences use exact matching source timestamp strings within the same feed slot. These comparisons remain exploratory because timestamp timezone and field comparability are unconfirmed. Wind direction during zero-speed records is reported as raw numeric distribution; no compass convention is presumed.

## One owner-executed read-only command

After the reviewed branch is present on `dva`, set `PROJECT_DIR` to its checked-out project directory and run this single command as an administrator:

```sh
sudo -u cfi-aqm /usr/bin/python3 "$PROJECT_DIR/deploy/mcv002_data_quality_audit.py" --db /var/lib/cfi-aqm-analytics/analytics.sqlite3
```

The script only opens the analytics copy read-only. It makes no file, database, service, or timer changes. The JSON output should be retained privately and not committed; it contains empirical aggregate values derived from operational monitoring history.

## Acceptance boundaries

| Criterion | Status | Evidence |
|---|---|---|
| FIX01 screenshots: provisioning and dashboard presentation described above | PASS (owner observed) | Owner acceptance statement |
| Audit script syntax and synthetic behavior | PASS when focused test passes | `tests/test_mcv002.py` |
| Audit is read-only against its SQLite input | PASS when focused test passes | URI-mode negative mutation test |
| Production analytics snapshot integrity and accumulated statistics | NOT ASSESSED | Owner command not yet run in this task |
| Production refresh/timer/service state | NOT ASSESSED | No production inspection performed |
| Measurement units, averaging semantics, timestamp zone/DST, or station class | UNCONFIRMED | See MCV-001 evidence register |

No measurement contract is promoted by empirical range, correlation, or timestamp results.

The audit uses `source_time_raw` as its source-slot identity. Because the source timestamp's timezone/fold semantics are not confirmed, repeated wall-clock labels around a possible DST fold cannot be distinguished and may be collapsed as one source slot. The audit reports that limitation rather than assigning an offset.
