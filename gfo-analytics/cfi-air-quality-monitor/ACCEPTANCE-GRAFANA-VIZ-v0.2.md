# CFI-AQM Grafana v0.2 acceptance record

## FIX06 deployment readiness correction

The VIZ-002 deployment previously restarted Grafana and immediately compared its listener set. The deployed journal showed the process starting at 01:51:48, automatic recovery restarting it at 01:51:51, and the HTTP listener appearing at 01:51:56. This confirms the deployment check could run during normal startup and report a false listener change.

FIX06 adds a bounded 30-second readiness check after the VIZ-002 deployment restart and automatic recovery restart, and after the explicit VIZ-002 rollback restart. The helper captures the pre-restart Grafana endpoint, compares normalized Grafana-owned TCP listener endpoints without PID, FD or queue fields, tolerates a temporarily absent listener, rejects any different Grafana address or port, and checks `/api/health` on that expected endpoint. Two consecutive successful listener and HTTP checks are required. The helper does not change Grafana network configuration.

Targeted tests cover delayed listener appearance, volatile `ss` fields, unexpected address and port rejection, the two-success requirement, and timeout. Full regression and payload checksum results are recorded in the FIX06 PR update. Production deployment remains NOT ASSESSED; no FIX06 command was run on `dva`.

## Candidate

- Branch: `dev/cfi-aqm-viz-002`
- Runtime deployment: **not performed**
- Phase 0 baseline: `VIZ-BASELINE-v0.2.md`
- Corrective review response: `VIZ-002-FIX01-ACCEPTANCE.md`
- Methods: `ANALYTICAL-METHODS-v0.2.md`

## Candidate acceptance matrix

| Area | Candidate evidence | Status |
|---|---|---|
| Evidence acquisition and source/RAW preservation | Changes affect sanitized analytics and dashboards; no collector units or evidence paths are changed | PASS by diff review; host state **NOT ASSESSED** |
| Stable station series and global timestamp order | One stable metric per station; results ordered `time,metric`; single-point markers configured visible | PASS in synthetic SQLite/JSON checks; actual plugin frames **NOT ASSESSED** |
| Source time semantics | Source zone is unconfirmed; no source UTC instant is invented. Charts use labelled first-seen time; latest table age is not assessed | PASS for conservative handling; source/operator contract **NOT ASSESSED** |
| Duplicate acquisition handling and corrections | Trend SQL does not join acquisition links; separate revisions remain visible. Latest selection uses parseable source wall label and deterministic revision, not last reacquisition | PASS in synthetic query tests |
| Acquisition diagnostics and repeated links | `julianday()` filters support UTC `Z`, offsets, fractions and inclusive bounds | PASS with exact same-day/cross-midnight synthetic results; Grafana API frame **NOT ASSESSED** |
| Coverage | Window is first-seen time; timezone-unconfirmed and unparsed labels counted separately | PASS with exact synthetic counts |
| Gap behavior | NULL delimiter is a 900-second operational heuristic, with no interpolation | PASS in synthetic query tests; publication cadence **NOT ASSESSED** |
| Units and thresholds | All 42 register entries are `UNCONFIRMED`; no threshold or conversion is enabled | PASS by register and query inspection |
| Recovery | Owner/group/mode/xattrs and contents validated; staged atomic restore and unique snapshots | PASS in isolated tests; live rollback **NOT ASSESSED** |
| Analytics serialization and fresh-generation verification | Root-controlled no-follow shared lock plus schema/integrity/contract-count check; approved timer/mask/drain transition gate | PASS by code/test review; systemd runtime **NOT ASSESSED** |
| Authenticated Grafana query/rendering | Credentials and target runtime unavailable to this session | **NOT ASSESSED** |
| Timers, RAW manifest and host health | Not checked on target | **NOT ASSESSED** |

## Deferred scope

Rolling averages, spatial differential/heatmaps, verified thresholds, external meteorology, and pollution/wind roses are not delivered or accepted. Runtime Grafana data-frame execution and the live post-deploy host state are not claimed as tested. See the corrective review response for each finding and owner-side steps.

## FIX04 namespace-safe pipeline lock acceptance

The production failure evidence supplied for FIX04 confirms that Debian 13 / systemd 257 maps only host UID/GID 1001 into the hardened service namespace. The lock directory and file remain host-owned by UID 0, but the service sees UID 65534, so FIX03's direct `st_uid == 0` check failed. FIX04 adds a root-created metadata attestation as a sibling in non-service-writable `/var/lib` and requires the runtime attestation to match the exact lock and parent identities, ctimes, group, mode, and link count. The candidate does not change namespace isolation or the existing host object permissions.

| FIX04 criterion | Evidence | Status |
|---|---|---|
| Host-root ownership remains authoritative | `initialize` refuses to issue the attestation unless the host namespace sees UID 0 and expected service GID/modes/link counts. The attestation directory is root:`cfi-aqm` 0750 and the record root:`cfi-aqm` 0440. | PASS in unprivileged unit fixtures for the initializer contract; production post-install ownership: **NOT ASSESSED** |
| UID 65534 is not accepted by itself | Namespace path requires a matching versioned attestation; an overflow UID with no record fails closed. Attestation binds host UID, object identities, ctimes and access metadata. | PASS in unit tests for missing attestation and replacement/metadata rejection; actual service success: **NOT ASSESSED** |
| Original UID-mapping failure reproduced | An actual disposable `systemd-run --user` unit with `PrivateUsers=yes`, `ProtectSystem=strict`, `ProtectHome=read-only`, `PrivateTmp=yes`, and `NoNewPrivileges=yes` showed `uid_map=1000 1000 1` and a host-root-owned `/etc/hosts` as UID 65534. The old `st_uid == 0` check exited 71 as expected. | PASS for the failure mechanism; exact cfi lock parent in a target-like root-owned fixture: **NOT ASSESSED** |
| Corrected helper succeeds under the same actual UID mapping | The reproducible acceptance harness uses the candidate helper against a disposable root-owned lock and runs it inside the same hardened unit properties. This environment cannot provision a real host-root-owned fixture or access the `cfi-aqm` user manager. | **NOT ASSESSED** |
| Non-root owner, including another unmapped owner, is rejected | Host initializer refuses non-root ownership; runtime requires exact attested inode/ctime and rejects a changed lock identity. No actual overflow-owner mutation was run because a root-owned disposable fixture is unavailable here. | Unit checks: PASS; actual overflow-owner namespace case: **NOT ASSESSED** |
| Wrong mode/group, symlink, extra hard link, replacement, and missing objects are rejected | Targeted regression tests exercise each fail-closed condition, including no-follow open and replacement/inode checks. | PASS in regression suite |
| Runtime and administrator contexts share one exclusion lock | Existing thread-level contention test passes. `systemd_namespace_lock_acceptance.py` tests both directions between a `PrivateUsers=yes` service and an unnamespaced host-context lock holder on a disposable fixture. | Existing test: PASS; actual namespace/host contention harness: **NOT ASSESSED** |
| Deployment and rollback preserve FIX03 transition behavior and overrides | FIX03 transition gate test still passes. FIX04 restore installs the namespace-safe helper and intentionally does not restore the archived FIX03 helper. | Gate regression: PASS; full deploy/rollback simulation: **NOT ASSESSED** |
| Collector, evidence, and existing timers unchanged | No collector, source database, RAW, manifest, timer, or production host changes were made in this worktree. | PASS by diff review; current production state: **NOT ASSESSED** |
| Existing regression suite and payload manifest | 57/57 unit tests pass; payload checksums pass after manifest refresh. | PASS |

### FIX05 attestation-parent GID correction

FIX05 maps the attested host GID through `/proc/self/gid_map`; only an unmapped host GID is represented by `/proc/sys/kernel/overflowgid`. Thus host `/var/lib` GID 0 maps to namespace GID 65534 in the confirmed `1001 1001 1` namespace, while direct host-side GID 0 remains GID 0. No UID or other attestation checks changed. Target host validation remains **NOT ASSESSED** because FIX05 was not deployed.

| FIX05 check | Evidence | Status |
|---|---|---|
| Production mapping root GID 0 to overflow GID 65534 | Targeted regression uses the confirmed one-entry `1001 1001 1` map. | PASS |
| Direct host mapping preserved | Targeted regression checks `0 0 4294967295` resolves host GID 0 to 0. | PASS |
| Unexpected observed GID rejected | Targeted regression checks observed GID 1001 does not match the unmapped host GID 0. | PASS |
| Changed attestation-parent identity rejected | Regression alters the attested directory inode and confirms fail-closed validation. | PASS |
| Production systemd check and deployment | No production commands were run. | **NOT ASSESSED** |

Overall FIX04 production runtime acceptance remains **NOT ASSESSED** until an administrator executes the disposable namespace acceptance harness and read-only host preflight described in `VIZ-002-FIX04-DEPLOYMENT.md`. Production deployment and rollback were not performed. PR #21 must remain open and unmerged pending independent review and owner-authorized acceptance.
