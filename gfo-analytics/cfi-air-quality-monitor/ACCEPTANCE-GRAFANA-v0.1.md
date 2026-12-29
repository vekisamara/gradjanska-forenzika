# CFI-AQM-P1-001 acceptance record

| Criterion | Prepared implementation | Host result |
|---|---|---|
| Existing collector and archive remain untouched | Synchronizer uses a read-only source URI and source data is only read | Pending owner install and before/after evidence |
| Local Grafana with authentication, loopback listener | Installer configures `127.0.0.1`, disables anonymous auth | Pending privileged installation |
| Separate analytics copy, refreshed every five minutes | User service/timer and atomic sanitized SQLite snapshot | Pending timer execution evidence |
| Grafana cannot write to source or archive | Private home plus dedicated read group, plugin read-only URI and attach disabled | Pending post-install permission checks |
| Three dashboards with honest timestamp/unit semantics | Three provisioned JSON dashboards; unknown UTC and units remain flagged/unset | Pending live data-source query validation |
| Integrity, freshness, coverage and capacity panels | Analytics snapshot exports counts/check result/space and computes freshness if UTC unambiguous | Pending live dashboard check |
| CSV and SSH tunnel | Native table CSV export; loopback SSH tunnel instructions | Pending workstation verification |
| Grafana shutdown leaves collector running | No dependency between Grafana and collector; timer remains separate | Pending controlled stop/start verification |
| Sanitized repository artifacts and tests | Baseline, deployment guide, dashboards, scripts, tests | 26 automated tests pass; shell and JSON syntax pass |
| Loopback throughout installation | Installer installs systemd HTTP bind override before APT package install and checks listeners | Static test passes; live listener verification pending |
| Exact SQLite plugin version | `grafana/plugins.lock` pins 4.1.3; installer checks manifest | Static test passes; installed version pending |
| Concurrent RAW integrity check | 10-minute pending window for unreferenced recent atomic blobs; no collector lock | Race test passes; live concurrency check pending |
| Rollback isolation | Separate rollback script stops only Grafana and analytics sync | Static test passes; execution not requested |

## Residual blockers

The target has no Grafana package installed and the current SSH account cannot perform privileged APT/systemd setup. The administrator must execute the reviewed install script, then provide sanitized service/timer output and acceptance observations. Until then, live station panels, scheduler refresh, installed filesystem isolation, and SSH-tunnel access are not claimed as complete.
