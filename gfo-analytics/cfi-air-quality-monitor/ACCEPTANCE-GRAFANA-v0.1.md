# CFI-AQM-P1-001 acceptance record

| Criterion | Prepared implementation | Host result |
|---|---|---|
| Existing collector and archive remain untouched | Synchronizer uses a read-only source URI and source data is only read | Pending owner install and before/after evidence |
| Grafana authentication and selected bind profile | LOOPBACK default and explicitly validated LAN address; anonymous access disabled | FIX03 prepared, not deployed; current owner-reported endpoint is LAN |
| Separate analytics copy, refreshed every five minutes | Snapshot producer → read-only transform → atomic sanitized SQLite snapshot | Pending timer execution evidence |
| Grafana cannot read/write source, RAW archive or staging snapshot | Private source home; staging mode `0700`; dedicated read group only on analytics copy; plugin read-only URI and attach disabled | Static permissions prepared; host checks pending |
| Three dashboards with honest timestamp/unit semantics | All nine SQL panels use native SQLite query model, Unix epoch ranges, SQL-safe station interpolation, and separate source/acquisition times | All nine execute on representative SQLite fixture; actual authenticated Grafana API check pending credentials |
| Integrity, freshness, coverage and capacity panels | Analytics snapshot exports counts/check result/space and computes freshness if UTC unambiguous | Pending live dashboard check |
| CSV and SSH tunnel | Native table CSV export; loopback SSH tunnel instructions | Pending workstation verification |
| Grafana shutdown leaves collector running | No dependency between Grafana and collector; timer remains separate | Pending controlled stop/start verification |
| Sanitized repository artifacts and tests | Baseline, deployment guide, dashboards, scripts, API smoke test | 35 automated tests pass; shell, Python and dashboard JSON checks pass |
| Loopback throughout clean installation | Installer defaults to loopback and checks listener after install/restart | Implemented and locally validated; runtime execution pending |
| Explicit LAN profile | Address must be local IPv4; no wildcard bind, auth remains enabled; firewall untouched | Address validation tests pass; runtime deployment pending |
| Exact SQLite plugin version | `grafana/plugins.lock` pins 4.1.3; installer checks manifest | Owner reports 4.1.3 installed; manifest verification pending |
| Concurrent snapshot/integrity checks | Backup API under writes; 10-minute pending window for unreferenced recent atomic RAW blobs; no collector lock | Concurrent write and RAW race tests pass; live host check pending |
| Rollback isolation | Separate rollback script stops Grafana and P1 pipeline/snapshot/analytics units only | Static test passes; execution not requested |

## Residual blockers

The owner reports FIX02 pipeline operational and functional acceptance 6/6 PASS. FIX03 has not been installed. The public health endpoint on the owner-reported LAN URL returned Grafana 13.4.1; its datasource API required authentication. No credential was available for an authenticated API query from this preparation. An administrator must run the FIX03 updater with the desired explicit profile, run `tests/grafana_api_smoke.py` with temporary credentials, and record sanitized results.
