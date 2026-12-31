# VIZ-002 production acceptance record

## Owner acceptance

On 2026-12-31, the owner confirmed that Grafana is operational and that the dashboard appearance is accepted following FIX06. This records the owner's functional and visual acceptance; it does not replace host-side integrity, timer, freshness, and deployed-payload checks.

## Read-only checks observed from the development session

SSH access to `dva` was available for the non-privileged checks below. No files or service configuration were changed.

| Check | Result |
|---|---|
| Grafana system service | PASS — `systemctl is-active grafana-server` returned `active` |
| Grafana package and health endpoint | PASS — package 13.4.1; `/api/health` returned HTTP 200 with `database: ok` and version 13.4.1 |
| Source SQLite `integrity_check` and full RAW SHA-256/reference coverage | NOT ASSESSED — requires root access to the protected evidence directory |
| Analytics SQLite integrity and latest sync time | NOT ASSESSED — requires root access to the read-only analytics file |
| Collector, daily-manifest and analytics-sync user timers | NOT ASSESSED — the `cfi-aqm` user-manager bus is private to that account |
| Installed analytics/dashboard payload matches the accepted candidate | NOT ASSESSED — protected deployment paths require root access |

The development SSH account's non-interactive `sudo` check returned `sudo: a password is required`. No password was requested or supplied, and no privileged command was attempted. The one-command verification below is prepared for an administrator to run. It performs only reads and prints aggregate integrity/status results.

## One-command final runtime verification

Stage the reviewed, clean candidate checkout at a root-controlled path on `dva`, then run:

```sh
PROJECT_DIR=/root/cfi-aqm-viz002-final/repo/gfo-analytics/cfi-air-quality-monitor
sudo bash "$PROJECT_DIR/deploy/verify_viz002_production_readonly.sh" \
  "$PROJECT_DIR" <FINAL_PR21_COMMIT_SHA>
```

The script checks the source database and every RAW blob with the existing read-only preflight, verifies the analytics SQLite integrity and that `sync_completed_at_utc` is at most 15 minutes old, confirms the three existing CFI user timers are active and enabled, checks Grafana/plugin versions and health, and compares the deployed analytics and dashboard files to the candidate. It does not restart services, trigger a sync, acquire an API key, or modify evidence or configuration.

## PR #21 disposition

Owner visual acceptance is recorded. PR #21 remains open and unmerged until the administrator reports a PASS from the single read-only verification above and the owner gives final merge approval. If any check fails, retain the PR open and report the failing check without changing production.
