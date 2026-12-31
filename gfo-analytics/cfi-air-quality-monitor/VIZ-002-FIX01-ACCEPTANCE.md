# CFI-AQM-VIZ-002-FIX02/FIX03 — Review response and transition validation

## Review disposition

No privileged deployment or production rollback was run. Runtime acceptance is **NOT ASSESSED**. PR #21 remains open and must not be merged until an owner reviews the corrective implementation and performs the required runtime acceptance.

| Review finding | Corrective implementation | Verification/status |
|---|---|---|
| P0-1: rollback lost owner/group/ACL metadata and removed destination before copy | Recovery helper now copies owner, group, mode, xattrs/ACLs and content into a sibling staging object; validates the snapshot digest; then atomically replaces files or atomically exchanges directories. Absent paths are recorded. | Recovery tests cover UID/GID/mode, read access, absent path, injected staging failure preserving destination, tampered snapshot rejection, symlink rejection, and atomic dashboard tree publish. Runtime rollback: **NOT ASSESSED**. |
| P0-2: privileged scripts trusted caller-writable tree, did not pin/verify payload, reused backup marker | Deploy/rollback require host `dva`, exact full reviewed commit, clean root-controlled staging, exact origin, no symlink components, SHA-256 payload manifest, and a unique root-only per-run snapshot. Snapshot identity and metadata digests are checked before restore. | Static/security tests and clean-tree/shell checks: PASS. Privileged execution: **NOT ASSESSED**. No sudoers changes. |
| P0-3: deployment could race analytics pipeline, reported false success, swallowed restore failures | A fixed runner and administrator deployment use the root-controlled no-follow lock, timer stop, last-ordered root-owned `ExecCondition` transition gate and active/pending-job drain. FIX02 records explicit approval for the maintenance pause and automatic install recovery. Deployment validates a fresh completion timestamp, SQLite integrity, required schema, 42 contract rows and ownership/mode before dashboard publication. | Unit/query tests and script checks: PASS. Disposable user-manager transition test: PASS. Effective target-manager properties and live datasource: **NOT ASSESSED**. |
| P0-4: diagnostics/repeat panels compared ISO strings to `datetime()` | Acquisition range filters now compare `julianday()` values, supporting `Z`, numeric offsets, fractional seconds, inclusive endpoints, and cross-midnight windows. | Exact synthetic result tests cover same-day and cross-midnight diagnostics and repeated links: PASS. Grafana API frame result: **NOT ASSESSED**. |
| P0-5: latest rows ranked by last acquisition | Latest value selection now prioritizes parseable source wall-clock label then deterministic sample revision; acquisition timestamps are displayed separately. Invalid labels cannot supersede parseable labels. No conversion to UTC is made until source timezone semantics are confirmed. | Regression test covers stale repeat, invalid time, and same-wall-time revision tie-break: PASS. Source-timezone contract remains **NOT ASSESSED**. |
| Additional: trend rows regressed globally by station grouping | Trend SQL orders globally by `time, metric`; metric identity stays stable and a NULL delimiter still marks large first-seen gaps. | Exact ordered synthetic query results: PASS. Actual plugin frame, series color, NULL rendering and one-point visibility: **NOT ASSESSED**. |
| Additional: coverage hid ineligible timestamps | Coverage is filtered by `first_seen_utc` and separately counts timezone-unconfirmed, unparsed, and UTC-eligible rows. | Exact invalid-time coverage count test: PASS. |
| Additional: timezone and 900s cadence were assumptions | Analytics leaves `source_time_utc` null and marks parseable source labels `timezone_unconfirmed`; trends use clearly labelled `first_seen_utc`. Methods identify 900 seconds as an operational display heuristic, not verified feed cadence. | Implemented/tested synthetically. External source/operator contract confirmation: **NOT ASSESSED**. |
| Additional: fixture used `temp` instead of `temperature` | Fixture now matches the source field register (`temperature`), and all trend target fields have non-empty representative rows. | Exact non-empty target query tests: PASS. Live source field parity: **NOT ASSESSED**. |
| Additional: P1/P2/P3 advanced analysis not delivered | Rolling averages, spatial differentials/heatmaps, verified thresholds, external meteorology and roses remain explicitly deferred. | **NOT IN SCOPE / NOT ACCEPTED** by this correction. |

## FIX02 follow-up findings

| Follow-up finding | FIX02 response | Verification/status |
|---|---|---|
| Shared lock could be replaced through the service-writable analytics directory; root redirection followed symlinks and truncated | Lock moved to `/var/lib/cfi-aqm-analytics-lock/pipeline.lock`, in a root-owned `0750` directory; lock is root:`cfi-aqm` `0440` (read-only; flock works on a read-only descriptor). A shared helper opens with `O_NOFOLLOW`, validates the actual descriptor (regular file, owner/group/mode, single link), and checks path/device/inode identity. No truncating open is used. | Symlink, no-truncation, inode replacement race, and competing invocation tests: PASS. Host permissions and service operation: **NOT ASSESSED**. |
| Legacy timer/manual job could cross the deployment or rollback transition | FIX03 stops the analytics timer, appends a unique root-owned gate drop-in under `/etc/systemd/user`, waits for active units and pending jobs to drain, makes changes under the root-controlled lock, then removes only its own gate and resumes pipeline/timer. The gate is an `ExecCondition` checked against a root-owned runtime marker. Existing unit files, masks, overrides, and unrelated drop-ins are preserved. Timeout leaves the timer stopped and transition gate installed for owner-directed recovery. | Disposable user-manager transition test: PASS. Effective target-manager properties and live restoration on `dva`: **NOT ASSESSED**. |
| Automatic recovery authorization was implicit | Deployment now refuses to run without `--owner-approved-pause --owner-approved-auto-recovery`; these flags explicitly record owner authorization for temporary analytics pause and narrowly scoped automatic restoration. Manual rollback separately requires `--owner-approved-rollback --owner-approved-pause`. | CLI guard tests/static checks: PASS. No production action was run. |
| Preflight used a root-only checkout and checksum path resolved from caller CWD | Keep reviewed deployment checkout root-only. Copy only `preflight_readonly.py` and `src/cfi_aqm.py` to a separate root-owned, `cfi-aqm`-group-readable `0750` directory, then invoke as the service user. Run SHA checking after `cd` to the project root; run `bash -n` in a loop. | Commands below corrected; production preflight: **NOT ASSESSED**. |

## FIX03 — systemd transition validation

### Review finding and implementation

The follow-up review established that `/etc/systemd/user` is earlier in the user-unit load path than `/run/user/$UID/systemd/user`. A runtime mask symlink at the lower-priority path can therefore be shadowed by an administrator-installed service file. The previous deployment and rollback scripts no longer rely on `systemctl --user mask --runtime` or `unmask`.

The narrow transition gate is installed only for these three analytics services:

- `cfi-aqm-analytics-pipeline.service`
- `cfi-aqm-snapshot.service`
- `cfi-aqm-analytics-sync.service`

It adds a unique, lexically last drop-in in each service's existing `/etc/systemd/user/*.service.d` directory, retaining every pre-existing unit and override. A root-owned `0600` marker in `/run` makes the added `ExecCondition` fail while the transition is active. The phase helper records the baseline `LoadState`, `FragmentPath`, and `UnitFileState`, verifies the effective `DropInPaths` and `ExecCondition` after each reload, and checks the marker and drop-in inode/content before removing only its own files. Both transition scripts inspect `ActiveState` and `list-jobs` before changing or restoring files. Existing masks cause a fail-closed refusal.

### Isolated systemd test

`tests/systemd_transition_acceptance.py` ran against the active disposable local user manager (systemd 257) using uniquely named temporary units and cleaned its exact files afterward. It reproduced all transition behaviors:

1. Baseline service was loaded from the user config path and executed once.
2. A symlink runtime mask in the lower-priority `systemd/user` path was shadowed: `LoadState=loaded` and `FragmentPath` remained the config service; a start executed the service body.
3. A scoped, last-ordered `ExecCondition` drop-in left the unit loaded at the same `FragmentPath`, showed the gate in `DropInPaths`, and blocked both a manual start and a timer-triggered start (sentinel count unchanged).
4. Removing the gate restored the original `LoadState`, `FragmentPath`, and `UnitFileState`; a timer-triggered service then executed.

This is an isolated disposable-unit test on the local user manager, not a separate daemon and not evidence of the effective `cfi-aqm` manager state on `dva`.

### Read-only `dva` preflight performed

SSH read-only checks observed: hostname `dva`; Grafana service `active`; listener `192.168.101.136:3000`; `cfi-aqm` reports `Linger=yes`, `State=lingering`, `RuntimePath=/run/user/1001`; and the installed pipeline, snapshot, sync service and sync timer files exist as root-owned `0644` regular files under `/etc/systemd/user`. `systemd-analyze --user unit-paths` under the available `veki` account lists `/etc/systemd/user` before `/run/user/1000/systemd/user`.

The authorized SSH account cannot inspect `cfi-aqm`'s user bus (`/run/user/1001/bus` is not visible in that session) and non-interactive sudo is unavailable. Therefore the following target-manager values remain **NOT ASSESSED**: effective `LoadState`, `FragmentPath`, `UnitFileState`, `DropInPaths`, `ExecCondition`, active state and pending jobs for the four analytics units; analytics timer/service restoration; and the service manager's unit-path output under `cfi-aqm`. No target unit was started, stopped, masked, reloaded, or modified.

Run this read-only command as an administrator on `dva` to collect those missing values. It does not alter unit state:

```sh
CFI_UID="$(id -u cfi-aqm)"
CFI_BUS="/run/user/$CFI_UID/bus"
sudo -u cfi-aqm env XDG_RUNTIME_DIR="/run/user/$CFI_UID" \
  DBUS_SESSION_BUS_ADDRESS="unix:path=$CFI_BUS" \
  systemd-analyze --user unit-paths
sudo -u cfi-aqm env XDG_RUNTIME_DIR="/run/user/$CFI_UID" \
  DBUS_SESSION_BUS_ADDRESS="unix:path=$CFI_BUS" \
  systemctl --user show \
  cfi-aqm-analytics-pipeline.service cfi-aqm-snapshot.service \
  cfi-aqm-analytics-sync.service cfi-aqm-analytics-sync.timer \
  -p Id -p LoadState -p FragmentPath -p UnitFileState -p ActiveState \
  -p SubState -p Result -p Job -p DropInPaths -p ExecCondition
sudo -u cfi-aqm env XDG_RUNTIME_DIR="/run/user/$CFI_UID" \
  DBUS_SESSION_BUS_ADDRESS="unix:path=$CFI_BUS" \
  systemctl --user list-jobs --no-pager
```

The deployment candidate itself verifies these unit properties before adding its gate and verifies the baseline after gate removal. These checks are not substitutes for collecting current target-manager evidence before an owner-authorized deployment.

## Repository verification

Run from `gfo-analytics/cfi-air-quality-monitor`:

```sh
PYTHONPATH=. python3 -m unittest discover -s tests -v
python3 -m compileall -q deploy tests src
for script in deploy/grafana-admin-viz002-deploy.sh deploy/grafana-admin-viz002-rollback.sh deploy/grafana-admin-install.sh; do bash -n "$script" || exit; done
sha256sum --check deploy/viz002-payload.sha256
```

These checks do not constitute production runtime acceptance.

## Owner-side non-privileged runtime acceptance

Run on `dva` without changing configuration:

```sh
hostname -s
systemctl is-active grafana-server
loginctl show-user cfi-aqm -p Linger -p State
curl --fail --silent --show-error --max-time 5 http://<existing-grafana-address>:3000/api/health
ss -ltn
git -C <reviewed-root-stage> status --short
git -C <reviewed-root-stage> rev-parse HEAD
```

Keep the address and any credentials out of public comments. The health endpoint only establishes Grafana process/API health; it does not establish datasource query success.

## Administrator-only read-only preflight (separate from deployment)

Run on `dva` after choosing a root-controlled reviewed staging path. These commands only inspect; they do not start/stop/reload services or write evidence. Do not use the daily `daily` subcommand because it writes a manifest.

```sh
PROJECT_DIR=/root/cfi-aqm-viz002-fix02/repo/gfo-analytics/cfi-air-quality-monitor
CFI_UID="$(id -u cfi-aqm)"
CFI_HOME="$(getent passwd cfi-aqm | cut -d: -f6)"
CFI_DATA="$CFI_HOME/.local/share/cfi-aqm"
CFI_BUS="/run/user/$CFI_UID/bus"

CFI_PREFLIGHT_DIR="/var/lib/cfi-aqm-preflight/<FIX02_COMMIT>"
sudo install -d -o root -g cfi-aqm -m 0750 "$CFI_PREFLIGHT_DIR"
sudo install -o root -g cfi-aqm -m 0640 "$PROJECT_DIR/deploy/preflight_readonly.py" "$CFI_PREFLIGHT_DIR/preflight_readonly.py"
sudo install -o root -g cfi-aqm -m 0640 "$PROJECT_DIR/src/cfi_aqm.py" "$CFI_PREFLIGHT_DIR/cfi_aqm.py"
sudo -u cfi-aqm /usr/bin/python3 "$CFI_PREFLIGHT_DIR/preflight_readonly.py" --data "$CFI_DATA"
sudo -u cfi-aqm /usr/bin/python3 "$CFI_PREFLIGHT_DIR/cfi_aqm.py" --data "$CFI_DATA" verify
sudo -u cfi-aqm env XDG_RUNTIME_DIR="/run/user/$CFI_UID" DBUS_SESSION_BUS_ADDRESS="unix:path=$CFI_BUS" systemctl --user list-timers --all
sudo -u cfi-aqm env XDG_RUNTIME_DIR="/run/user/$CFI_UID" DBUS_SESSION_BUS_ADDRESS="unix:path=$CFI_BUS" systemctl --user is-active cfi-aqm-collect.timer cfi-aqm-daily.timer cfi-aqm-analytics-sync.timer
sudo -u cfi-aqm env XDG_RUNTIME_DIR="/run/user/$CFI_UID" DBUS_SESSION_BUS_ADDRESS="unix:path=$CFI_BUS" systemctl --user show cfi-aqm-collect.service cfi-aqm-analytics-pipeline.service -p ActiveState -p SubState -p Result -p ExecMainStatus
```

Use these additional read-only checks for the installed plugin and datasource (do not print credentials or the whole provisioning file):

```sh
sudo python3 -c 'import json; p="/var/lib/grafana/plugins/frser-sqlite-datasource/plugin.json"; print(json.load(open(p))["info"]["version"])'
sudo grep -F 'mode=ro&_pragma=query_only(1)' /etc/grafana/provisioning/datasources/cfi-aqm.yaml
sudo ss -H -ltn | awk '$4 ~ /:3000$/ {print $4}'
```

Record only sanitized output. Existing ongoing acquisition means full live database file hashes may change; compare stable evidence IDs, payload digests, manifest checks, and counts instead.

## Root-controlled staging and prepared commands

These commands are a prepared procedure only; they were **not executed**. First obtain explicit owner approval for the reviewed commit on `dva`. The `/root` checkout stays mode `0700` and is used only by the administrator. The two service-readable preflight files are copied separately as shown above. First obtain explicit owner approval for the reviewed commit and the temporary analytics pause on `dva`. Replace `<FIX02_COMMIT>` with the full SHA reported by the updated PR after this correction is pushed.

```sh
sudo install -d -o root -g root -m 0700 /root/cfi-aqm-viz002-fix02
sudo git clone --no-checkout https://github.com/vekisamara/gradjanska-forenzika /root/cfi-aqm-viz002-fix02/repo
sudo git -C /root/cfi-aqm-viz002-fix02/repo fetch origin dev/cfi-aqm-viz-002
sudo git -C /root/cfi-aqm-viz002-fix02/repo checkout --detach <FIX02_COMMIT>
```

Then use the repository subtree as the staged project directory:

```sh
PROJECT_DIR=/root/cfi-aqm-viz002-fix02/repo/gfo-analytics/cfi-air-quality-monitor
sudo git -C "$PROJECT_DIR" rev-parse HEAD
sudo git -C "$PROJECT_DIR" status --short
sudo bash -c 'cd "$1" && sha256sum --check deploy/viz002-payload.sha256' _ "$PROJECT_DIR"
```

After reviewing the displayed full hash, clean status, and checksum result, and only after approval:

```sh
PROJECT_DIR=/root/cfi-aqm-viz002-fix02/repo/gfo-analytics/cfi-air-quality-monitor
sudo bash "$PROJECT_DIR/deploy/grafana-admin-viz002-deploy.sh" "$PROJECT_DIR" <FIX02_COMMIT> --owner-approved-pause --owner-approved-auto-recovery
```

The script prints a unique recovery snapshot ID. Keep that ID. The prepared rollback syntax is:

```sh
PROJECT_DIR=/root/cfi-aqm-viz002-fix02/repo/gfo-analytics/cfi-air-quality-monitor
sudo bash "$PROJECT_DIR/deploy/grafana-admin-viz002-rollback.sh" "$PROJECT_DIR" <FIX02_COMMIT> <SNAPSHOT_ID> --owner-approved-rollback --owner-approved-pause
```

Rollback is also a privileged production change and requires separate explicit owner approval. Do not run it just because a postflight check fails. The deployment command approval flags authorize only its temporary analytics pause and automatic in-script recovery from a failed installation; they do not authorize later manual rollback.

## Deployment and postflight gate

Do not run either privileged script until the owner explicitly approves the exact commit and host. Use root-controlled staging, a clean checkout, the full commit hash and payload checksum verification. After deployment, verify the reported analytics generation and run authenticated read-only Grafana queries for each dashboard and station selector/time range. Test no-write datasource behavior, stale/missing rows, first-seen time labels, exact repeat/diagnostic row counts, and the next automatic refresh. Then repeat the read-only evidence preflight and verify collector plus all timers remain active. Record screenshots/query rows sanitized of raw sensitive data, exact commit, status outputs, and the retained rollback snapshot ID.

If runtime validation fails, do not execute rollback without separate explicit owner approval. Only the owner can mark runtime acceptance PASS from collected evidence.

## FIX04 namespace failure follow-up

The confirmed production failure was caused by the sandbox's UID map, not by lock-file permissions: host root UID 0 was unmapped and appeared as overflow UID 65534. FIX04 preserves `root:cfi-aqm` ownership and the 0750/0440 host modes. A host-side root initializer validates real ownership and atomically writes a root-controlled attestation bound to the lock and parent identities, ctimes, group, mode, and link count. Runtime validation accepts an overflow owner only when those fields match; it does not accept the overflow number by itself. The shared no-follow flock inode, replacement checks, and FIX03 transition gate remain in use.

The recovery path intentionally retains the FIX04 lock helper instead of restoring the old FIX03 helper. This prevents successful data/config recovery from reintroducing the confirmed namespace failure. The precise security boundary and separate preflight/deployment/rollback procedures are in `VIZ-002-FIX04-DEPLOYMENT.md`.

A local active systemd user manager (Debian-compatible systemd with `PrivateUsers=yes`) reproduced the mapping on a read-only root-owned `/etc/hosts`: UID map `1000 1000 1`, observed file UID `65534`; a direct root UID check exited 71. No usable host-root-owned temporary lock fixture or target `cfi-aqm` systemd bus was available for this turn, so successful FIX04 lock validation, overflow-owner attack rejection, cross-context runtime contention, and deploy/rollback simulation are explicitly **NOT ASSESSED**. See the criterion table in `ACCEPTANCE-GRAFANA-VIZ-v0.2.md`.

The available SSH read-only preflight on `dva` reconfirmed `cfi-aqm` Linger=yes/State=lingering and that Grafana is active. The installed analytics units remain root-owned regular files. The session could not read `/run/user/1001/bus`; `sudo -n -u cfi-aqm` requires an interactive password. Consequently the current production lock object and effective `cfi-aqm` manager unit properties were not inspected in this session. No production command was run.
