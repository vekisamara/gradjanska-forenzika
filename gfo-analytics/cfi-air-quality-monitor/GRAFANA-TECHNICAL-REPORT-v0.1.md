# CFI-AQM-P1-001 technical report v0.1

## Result

The owner reports the FIX02 snapshot/analytics pipeline operational on Debian 13 with Grafana 13.4.1, SQLite 3.46.1 and plugin 4.1.3, plus owner functional acceptance 6/6 PASS. FIX03 consolidates the runtime-validated datasource URI and dashboard query model, adds explicit LOOPBACK/LAN bind profiles, and prepares an idempotent Grafana-only update/restore path. FIX03 has not been deployed.

## Implementation and evidence

- A dedicated snapshot producer opens the live source through SQLite `mode=ro` and uses the Backup API into a standalone staging file. It normalizes only staging to DELETE journal mode, checks integrity, closes it without sidecars, fsyncs, and atomically replaces the prior staging snapshot.
- The failure was reproduced locally on SQLite 3.46.1 using a WAL-mode disposable DB with absent `-wal`/`-shm` and a read-only source directory. The local error text was `attempt to write a readonly database`; both it and the host-reported `unable to open database file` are `sqlite3.OperationalError` at WAL/SHM coordination.
- The analytics transformation service remains read-only on staging and RAW inputs, selects normalized acquisition/sample/observation lineage, and atomically publishes only the analytics output.
- It checks every referenced RAW JSON blob against its filename, recorded digest and presence. New unreferenced files younger than 10 minutes are marked pending because the collector atomically creates RAW before committing the acquisition row; older unreferenced files become integrity failures. It does not acquire the collector lock or delay collection.
- It does not publish RAW content, source paths, HTTP error messages or acquisition `raw_path` values to the analytics database.
- The temporary analytics SQLite file is integrity-checked, fsynced and atomically renamed. The collector's DB and files remain read-only inputs.
- The Grafana service account receives read access only to `/var/lib/cfi-aqm-analytics/analytics.sqlite3`, via a shared read group. The source home remains inaccessible; plugin mode is read-only, query-only is retained, and SQLite attachment is disabled.
- The clean installer defaults to `127.0.0.1` and validates an explicit LAN IPv4 against current local interface addresses. It sets the systemd environment override before package startup and rejects wildcard or mismatched listeners. Firewall rules are never modified.
- The SQLite datasource plugin is locked to v4.1.3 and the installed manifest is checked before provisioning.
- Dashboards use `Europe/Sarajevo`. Source sample times are not converted into UTC when ambiguous or nonexistent. Trends are explicitly endpoint acquisition-time snapshots, not a claim of five-minute sensor sampling.
- All nine dashboard SQL queries execute against representative sanitized SQLite data, including single, multiple and All station selections and epoch range filtering. Table and time-series result conventions are checked. Read-only query enforcement and re-query after atomic SQLite replacement are covered locally.
- The Python suite passes 35 tests, including the previous FIX02 WAL/SHM cases. `tests/grafana_api_smoke.py` now exercises the authenticated `/api/ds/query` endpoint for all panels and rejects a write query. The reported host health endpoint returned Grafana 13.4.1; datasource API returned 401 unauthenticated. No credentials were available, so authenticated API execution against the host is still pending.
- SQLite datasource uses `file:/var/lib/cfi-aqm-analytics/analytics.sqlite3?mode=ro&_pragma=query_only(1)`. Grafana suggested plugin preinstallation is disabled with the Grafana 13 supported setting; the installed SQLite plugin remains pinned and is not replaced by FIX03.
- Install, upgrade and rollback scripts preserve preexisting Grafana configuration in a root-only local recovery directory. The FIX03 updater does not touch the collector, source, RAW, staging, analytics timer or firewall.

## Host status

The owner supplied the runtime validation and functional acceptance result. The connected account does not have Grafana credentials or privileged host access. No FIX03 administrative command has been executed. The current LAN profile and firewall policy were not independently inspected.

## Remaining acceptance work

After administrator deploys FIX03 with an explicitly selected profile: run the authenticated Grafana API smoke test, confirm all nine panels and station selections, verify read-only datasource behavior, inspect the active listener, and capture sanitized results. Confirm firewall restrictions and DHCP reservation for LAN mode. TLS remains required before broader or untrusted network exposure.
