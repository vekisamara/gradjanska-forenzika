# CFI-AQM-P1-001 acceptance record

| Criterion | Prepared implementation | Host result |
|---|---|---|
| Existing collector and archive remain untouched | Synchronizer uses a read-only source URI and source data is only read | Pending owner install and before/after evidence |
| Local Grafana with authentication, loopback listener | Owner reports Grafana 13.4.1 active; prior installer sets `127.0.0.1`, disables anonymous auth | Pending post-install listener/auth verification |
| Separate analytics copy, refreshed every five minutes | Snapshot producer → read-only transform → atomic sanitized SQLite snapshot | Pending timer execution evidence |
| Grafana cannot read/write source, RAW archive or staging snapshot | Private source home; staging mode `0700`; dedicated read group only on analytics copy; plugin read-only URI and attach disabled | Static permissions prepared; host checks pending |
| Three dashboards with honest timestamp/unit semantics | Three provisioned JSON dashboards; unknown UTC and units remain flagged/unset | Pending live data-source query validation |
| Integrity, freshness, coverage and capacity panels | Analytics snapshot exports counts/check result/space and computes freshness if UTC unambiguous | Pending live dashboard check |
| CSV and SSH tunnel | Native table CSV export; loopback SSH tunnel instructions | Pending workstation verification |
| Grafana shutdown leaves collector running | No dependency between Grafana and collector; timer remains separate | Pending controlled stop/start verification |
| Sanitized repository artifacts and tests | Baseline, deployment guide, dashboards, scripts, tests | 30 automated tests pass; shell and JSON syntax pass |
| Loopback throughout installation | Installer installs systemd HTTP bind override before APT package install and checks listeners | Static test passes; live listener verification pending |
| Exact SQLite plugin version | `grafana/plugins.lock` pins 4.1.3; installer checks manifest | Owner reports 4.1.3 installed; manifest verification pending |
| Concurrent snapshot/integrity checks | Backup API under writes; 10-minute pending window for unreferenced recent atomic RAW blobs; no collector lock | Concurrent write and RAW race tests pass; live host check pending |
| Rollback isolation | Separate rollback script stops Grafana and P1 pipeline/snapshot/analytics units only | Static test passes; execution not requested |

## Residual blockers

The owner reports Grafana 13.4.1/plugin 4.1.3 active and analytics timer enabled, but the existing sync service fails on WAL/SHM snapshot. The connected SSH account cannot perform privileged systemd setup. The administrator must approve and execute the narrow FIX02 updater, then provide sanitized service/timer output and acceptance observations. Until then, successful pipeline refresh, installed staging isolation, live station panels and SSH-tunnel access are not claimed as complete.
