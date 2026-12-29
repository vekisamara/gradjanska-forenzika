# CFI-AQM-P1-001 technical report v0.1

## Result

The deployable Grafana package, isolated analytics pipeline, systemd user timer, datasource provisioning and three dashboards are prepared on `dev/cfi-aqm-grafana-001`. Owner-reported host state is Grafana 13.4.1 and plugin 4.1.3 active, while the enabled analytics sync service fails at read-only SQLite backup. The FIX02 pipeline is not deployed. The collector and source archive have not been modified; the connected account has no privileged access.

## Implementation and evidence

- A dedicated snapshot producer opens the live source through SQLite `mode=ro` and uses the Backup API into a standalone staging file. It normalizes only staging to DELETE journal mode, checks integrity, closes it without sidecars, fsyncs, and atomically replaces the prior staging snapshot.
- The failure was reproduced locally on SQLite 3.46.1 using a WAL-mode disposable DB with absent `-wal`/`-shm` and a read-only source directory. The local error text was `attempt to write a readonly database`; both it and the host-reported `unable to open database file` are `sqlite3.OperationalError` at WAL/SHM coordination.
- The analytics transformation service remains read-only on staging and RAW inputs, selects normalized acquisition/sample/observation lineage, and atomically publishes only the analytics output.
- It checks every referenced RAW JSON blob against its filename, recorded digest and presence. New unreferenced files younger than 10 minutes are marked pending because the collector atomically creates RAW before committing the acquisition row; older unreferenced files become integrity failures. It does not acquire the collector lock or delay collection.
- It does not publish RAW content, source paths, HTTP error messages or acquisition `raw_path` values to the analytics database.
- The temporary analytics SQLite file is integrity-checked, fsynced and atomically renamed. The collector's DB and files remain read-only inputs.
- The Grafana service account receives read access only to `/var/lib/cfi-aqm-analytics/analytics.sqlite3`, via a shared read group. The source home remains inaccessible; plugin mode is read-only, query-only is retained, and SQLite attachment is disabled.
- The installer sets a systemd environment override for loopback before invoking APT, then verifies every Grafana listener is on `127.0.0.1`. If a preexisting active Grafana listener is not loopback-only, installation aborts before changes.
- The SQLite datasource plugin is locked to v4.1.3 and the installed manifest is checked before provisioning.
- Dashboards use `Europe/Sarajevo`. Source sample times are not converted into UTC when ambiguous or nonexistent. Trends are explicitly endpoint acquisition-time snapshots, not a claim of five-minute sensor sampling.
- SQL in all provisioned panels was executed against a synthetic analytics database. The Python suite passes 30 tests, including a reproduction of the WAL read-only sandbox failure, absent-WAL/SHM snapshot, concurrent writes and interrupted publish preservation. `bash -n`, Python compilation, JSON parsing and `git diff --check` pass.

## Host status

The earlier read-only preflight found sufficient disk and RAM and active existing CFI containers. Current Grafana/plugin and analytics timer failure details are owner-provided; collector DB/archive remain inaccessible to the connected non-admin account, so their current state was not independently inspected. No privileged command has been executed by this FIX02 work.

## Remaining acceptance work

After owner approval and the narrow FIX02 deploy script: verify two complete five-minute pipeline runs; compare live dashboard values with source rows; verify read-only permissions and RAW digest status; confirm all three station IDs; test CSV; use the SSH tunnel; and stop/start Grafana while confirming the collector advances independently. Record only sanitized counts, status and timestamps in the PR.
