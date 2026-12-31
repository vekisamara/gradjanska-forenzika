# VIZ-003 dashboard deployment procedure

This procedure is for a future owner-authorized dashboard-only deployment to `dva`. No command in this document was executed against production while preparing VIZ-003.

FIX01 uses native Text panels for string assessment messages (`NOT ASSESSED`). Native Stat panels now return numeric-only fields; their `noValue` option renders a null source observation as `NO VALID OBSERVATION`. The station cards show raw numbers in neutral styling and identify provisional/unconfirmed contract state. This follows Grafana’s documented Stat and standard field options; the SQLite datasource remains the existing read-only datasource.

## Preconditions

1. Review the branch commit and the dashboard/query/test results.
2. Obtain explicit owner authorization to install this dashboard.
3. Confirm the existing Grafana provisioning provider still loads `/etc/grafana/provisioned-dashboards/cfi-aqm` and the datasource UID is `cfi-aqm-sqlite`.
4. Stage the reviewed repository commit in a root-owned, non-writable-by-group/other directory using the established FIX06 staging procedure.
5. Verify the VIZ-003 payload manifest before copying.

## Dashboard-only install

From the staged project directory on `dva`, after approval and after replacing `EXPECTED_COMMIT` with the reviewed full commit SHA:

```sh
set -eu
EXPECTED_COMMIT='REPLACE_WITH_REVIEWED_40_CHARACTER_COMMIT'
test "$(git rev-parse HEAD)" = "$EXPECTED_COMMIT"
test -z "$(git status --porcelain --untracked-files=all)"
sha256sum --check deploy/viz003-payload.sha256
test -f /etc/grafana/provisioning/dashboards/cfi-aqm.yaml
grep -Fq 'uid: cfi-aqm-sqlite' /etc/grafana/provisioning/datasources/cfi-aqm.yaml
DASH=/etc/grafana/provisioned-dashboards/cfi-aqm/banja-luka-city-overview.json
BACKUP_ROOT=/var/lib/cfi-aqm-grafana-viz003-fix01
test -f "$DASH" && test ! -L "$DASH"
test ! -e "$BACKUP_ROOT"
install -d -o root -g root -m 0700 "$BACKUP_ROOT"
install -o root -g root -m 0600 "$DASH" "$BACKUP_ROOT/dashboard.json"
sha256sum "$BACKUP_ROOT/dashboard.json" > "$BACKUP_ROOT/dashboard.sha256"
install -o root -g grafana -m 0640 \
  grafana/dashboards/banja-luka-city-overview.json \
  "$DASH.new"
mv -f "$DASH.new" "$DASH"
```

Provisioned dashboards are watched by the existing provider. Do not restart Grafana or alter its service, datasource, network, security, analytics pipeline, collector, evidence files, manifests, timers or lock. If Grafana does not load the file, stop and investigate the existing provider logs; do not broaden the change. Verify the dashboard UID/title and datasource from Grafana after the file is provisioned.

After it loads, inspect one station card with a numeric value and one missing metric. The first should show the numeric raw value and its unit/period evidence label; the missing one should show `NO VALID OBSERVATION`. Check one top assessment card displays `NOT ASSESSED`, rather than `No data`. These are UI acceptance checks; development validation covered the JSON and SQL against synthetic SQLite data but did not call the production Grafana API.

The optional accumulated-history timestamp check is separate and read-only. After staging this reviewed branch, the owner may run:

```sh
sudo -u cfi-aqm /usr/bin/python3 "$PROJECT_DIR/deploy/mcv001_timestamp_audit.py" \
  --db /var/lib/cfi-aqm-analytics/analytics.sqlite3
```

It returns aggregate counts and delay summaries only; it does not write to the source database. Timestamp correlation still requires operator confirmation of timezone and DST semantics.

## Rollback

With owner authorization, verify `$BACKUP_ROOT/dashboard.sha256`, then restore only the previous dashboard JSON atomically:

```sh
set -eu
DASH=/etc/grafana/provisioned-dashboards/cfi-aqm/banja-luka-city-overview.json
BACKUP_ROOT=/var/lib/cfi-aqm-grafana-viz003-fix01
(cd "$BACKUP_ROOT" && sha256sum --check dashboard.sha256)
test -f "$BACKUP_ROOT/dashboard.json" && test ! -L "$BACKUP_ROOT/dashboard.json"
install -o root -g grafana -m 0640 "$BACKUP_ROOT/dashboard.json" "$DASH.rollback"
mv -f "$DASH.rollback" "$DASH"
```

Keep the root-only backup until the owner closes acceptance. Do not use the broad VIZ-002 rollback scripts, which manage earlier dashboard and runtime payloads. Verify the three existing dashboards remain provisioned and the source collector/analytics pipeline remain untouched.
