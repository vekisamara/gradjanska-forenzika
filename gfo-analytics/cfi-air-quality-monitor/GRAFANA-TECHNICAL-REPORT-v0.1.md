# CFI-AQM-P1-001 technical report v0.1

## Result

The deployable Grafana package, isolated analytics synchronizer, systemd user timer, datasource provisioning and three dashboards are prepared on `dev/cfi-aqm-grafana-001`. The collector and source archive were not modified. The host installation and live acceptance are pending administrator execution because the connected account has no privileged access and Grafana is not installed.

## Implementation and evidence

- The synchronizer opens the source database through SQLite read-only mode, takes one consistent backup snapshot, selects only normalized acquisition/sample/observation lineage, and computes a sanitized status row.
- It checks every referenced RAW JSON blob against its filename, recorded digest and presence. New unreferenced files younger than 10 minutes are marked pending because the collector atomically creates RAW before committing the acquisition row; older unreferenced files become integrity failures. It does not acquire the collector lock or delay collection.
- It does not publish RAW content, source paths, HTTP error messages or acquisition `raw_path` values to the analytics database.
- The temporary analytics SQLite file is integrity-checked, fsynced and atomically renamed. The collector's DB and files remain read-only inputs.
- The Grafana service account receives read access only to `/var/lib/cfi-aqm-analytics/analytics.sqlite3`, via a shared read group. The source home remains inaccessible; plugin mode is read-only, query-only is retained, and SQLite attachment is disabled.
- The installer sets a systemd environment override for loopback before invoking APT, then verifies every Grafana listener is on `127.0.0.1`. If a preexisting active Grafana listener is not loopback-only, installation aborts before changes.
- The SQLite datasource plugin is locked to v4.1.3 and the installed manifest is checked before provisioning.
- Dashboards use `Europe/Sarajevo`. Source sample times are not converted into UTC when ambiguous or nonexistent. Trends are explicitly endpoint acquisition-time snapshots, not a claim of five-minute sensor sampling.
- SQL in all provisioned panels was executed against a synthetic analytics database. The Python suite passes 26 tests. `bash -n`, Python compilation, JSON parsing and `git diff --check` pass.

## Host status

The read-only preflight found no Grafana package, sufficient disk and RAM, and active existing CFI containers. The collector's private DB/archive and current timer state were not independently readable from the connected non-admin account, so current integrity and timer evidence remain those previously reported by the owner. The prepared administrator runbook includes post-install commands to verify Grafana loopback binding, file isolation, timer activity and the service journal. No privileged command has been executed by this deployment work.

## Remaining acceptance work

After the owner runs the installer: verify two five-minute sync runs; compare live dashboard values with source rows; verify read-only permissions and RAW digest status; confirm all three station IDs; test CSV; use the SSH tunnel; and stop/start Grafana while confirming the collector advances independently. Record only sanitized counts, status and timestamps in the PR.
