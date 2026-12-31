# VIZ-003 dashboard deployment procedure

This procedure is for a future owner-authorized dashboard-only deployment to `dva`. No command in this document was executed against production while preparing VIZ-003.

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
test ! -e /etc/grafana/provisioned-dashboards/cfi-aqm/banja-luka-city-overview.json
install -o root -g grafana -m 0640 \
  grafana/dashboards/banja-luka-city-overview.json \
  /etc/grafana/provisioned-dashboards/cfi-aqm/banja-luka-city-overview.json.new
mv -f /etc/grafana/provisioned-dashboards/cfi-aqm/banja-luka-city-overview.json.new \
  /etc/grafana/provisioned-dashboards/cfi-aqm/banja-luka-city-overview.json
```

Provisioned dashboards are watched by the existing provider. Do not restart Grafana or alter its service, datasource, network, security, analytics pipeline, collector, evidence files, manifests, timers or lock. If Grafana does not load the file, stop and investigate the existing provider logs; do not broaden the change. Verify the dashboard UID/title and datasource from Grafana after the file is provisioned.

## Rollback

With owner authorization, remove only `/etc/grafana/provisioned-dashboards/cfi-aqm/banja-luka-city-overview.json`. Do not use the broad VIZ-002 rollback scripts, which manage earlier dashboard and runtime payloads. Verify the three existing dashboards remain provisioned and the source collector/analytics pipeline remain untouched.
