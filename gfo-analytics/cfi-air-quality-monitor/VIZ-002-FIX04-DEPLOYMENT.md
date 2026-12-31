# CFI-AQM VIZ-002-FIX04 — lock namespace deployment and acceptance

## Scope and state

FIX04 corrects pipeline-lock validation under the user namespace used by the hardened `cfi-aqm` systemd service. It does not change collector or database files, RAW evidence, manifests, service timers, or the FIX03 transition gate. No production deployment or rollback is authorized by this document.

The implementation keeps the existing host objects:

- `/var/lib/cfi-aqm-analytics-lock`: `root:cfi-aqm`, mode `0750`.
- `pipeline.lock`: `root:cfi-aqm`, mode `0440`, one hard link.

A root-only initialization step now also creates the sibling `/var/lib/cfi-aqm-analytics-lock.pipeline-lock-ownership.json` with mode `0440`, group `cfi-aqm`, and one link. It lives in `/var/lib`, outside the service-readable lock directory; the service group cannot create or replace it. The record binds host-root UID and service GID to the lock directory and lock device/inode, modes, lock link count, and ctimes.

## Trust boundary

The root initializer runs outside the service user namespace. It refuses to attest unless it sees the actual lock directory and lock as UID 0, with the required group, mode, regular-file type, and link count. It writes the attestation atomically in `/var/lib`. The service group has read/search access but no write access to the lock directory, `/var/lib`, or the record.

The sandboxed service does not treat UID 65534 as root. It accepts an unmapped/overflow owner only when the root-created record matches the exact directory and open lock device/inode and the current group, modes, link count, and ctimes. A changed owner updates ctime and invalidates the record. A path replacement changes the inode; symlinks, hard links, missing records and missing lock files fail closed. Host-side administrative processes still validate UID 0 directly and also enforce the attestation identity.

The attestation is a local trust record, not a signature. Its authority comes from root-only creation and the non-writable host directory. Do not move it to service-writable storage or generate it from inside a user namespace. Any administrator ownership or metadata change requires running the root initializer again after verifying the expected host ownership.

Rollback and automatic recovery retain the FIX04 lock helper. They deliberately do not restore the archived FIX03 lock helper, which would reintroduce the confirmed namespace failure. Other backed-up application and dashboard files continue to use the existing FIX03 recovery flow.

## Administrator-only disposable namespace test

The acceptance test requires a real root-owned disposable fixture and an active user manager for the specified service account. The test itself does not modify the fixture; it creates only transient user units. Use a unique directory and remove only those exact fixture files after review.

```sh
PROJECT_DIR=/root/cfi-aqm-viz002-fix04/repo/gfo-analytics/cfi-air-quality-monitor
FIXTURE=/var/lib/cfi-aqm-lock-test-<unique-id>
CFI_UID="$(id -u cfi-aqm)"
CFI_GID="$(id -g cfi-aqm)"
CFI_BUS="/run/user/$CFI_UID/bus"

sudo install -d -o root -g "$CFI_GID" -m 0750 "$FIXTURE"
sudo /usr/bin/python3 "$PROJECT_DIR/deploy/secure_pipeline_lock.py" --lock "$FIXTURE/pipeline.lock" init
sudo stat -c '%n uid=%u gid=%g mode=%a type=%F links=%h inode=%i ctime=%Z' "$FIXTURE" "$FIXTURE/pipeline.lock" "${FIXTURE}.pipeline-lock-ownership.json"

# The probe runs a transient service with PrivateUsers and the candidate's
# ProtectSystem/ProtectHome/PrivateTmp/NoNewPrivileges controls. It first proves
# the old UID==0 check sees overflow UID, then runs candidate check and exercises
# runtime/host-context lock exclusion in both acquisition orders.
sudo install -o root -g "$CFI_GID" -m 0640 "$PROJECT_DIR/deploy/secure_pipeline_lock.py" "$FIXTURE/secure_pipeline_lock.py"
sudo install -o root -g "$CFI_GID" -m 0640 "$PROJECT_DIR/tests/systemd_namespace_lock_acceptance.py" "$FIXTURE/systemd_namespace_lock_acceptance.py"
sudo -u cfi-aqm env XDG_RUNTIME_DIR="/run/user/$CFI_UID" \
  DBUS_SESSION_BUS_ADDRESS="unix:path=$CFI_BUS" /usr/bin/python3 \
  "$FIXTURE/systemd_namespace_lock_acceptance.py" \
  --helper "$FIXTURE/secure_pipeline_lock.py" \
  --lock "$FIXTURE/pipeline.lock" --service-user cfi-aqm
```

This procedure is not a production deployment. It creates an isolated disposable lock directory and transient systemd jobs. The suite must report: old root-UID check fails with the mapped overflow UID; FIX04 `check` passes in the same namespace; and runtime/host-context lock holders serialize in each order.

Additional destructive metadata checks belong only on this disposable fixture. For each case, first save the exact root-owned fixture identity and reinitialize after restoration. Test non-root owner (including an unmapped host UID), wrong group/mode, symlink, extra hard link, replacement inode, missing lock, and missing/tampered attestation. The candidate must reject each. Never run these mutations against the production lock directory.

## Read-only production preflight

First verify the host metadata directly as administrator; these commands do not change files or unit state:

```sh
LOCK_DIR=/var/lib/cfi-aqm-analytics-lock
LOCK="$LOCK_DIR/pipeline.lock"
ATTEST="${LOCK_DIR}.pipeline-lock-ownership.json"
CFI_UID="$(id -u cfi-aqm)"
CFI_GID="$(id -g cfi-aqm)"
CFI_BUS="/run/user/$CFI_UID/bus"

hostname -s
sudo stat -c '%n uid=%u gid=%g mode=%a type=%F links=%h inode=%i ctime=%Z' "$LOCK_DIR" "$LOCK" "$ATTEST"
sudo /usr/bin/python3 "$PROJECT_DIR/deploy/secure_pipeline_lock.py" check
sudo -u cfi-aqm env XDG_RUNTIME_DIR="/run/user/$CFI_UID" \
  DBUS_SESSION_BUS_ADDRESS="unix:path=$CFI_BUS" systemctl --user show \
  cfi-aqm-analytics-pipeline.service cfi-aqm-analytics-sync.timer \
  -p LoadState -p FragmentPath -p UnitFileState -p ActiveState -p SubState -p Result -p Job
sudo -u cfi-aqm env XDG_RUNTIME_DIR="/run/user/$CFI_UID" \
  DBUS_SESSION_BUS_ADDRESS="unix:path=$CFI_BUS" systemctl --user list-jobs --no-pager
```

After the candidate is available in a service-readable root-controlled preflight directory, invoke the `check` action through a transient unit with the same namespace properties. The action opens read-only and does not acquire the lock or write data:

```sh
sudo -u cfi-aqm env XDG_RUNTIME_DIR="/run/user/$CFI_UID" \
  DBUS_SESSION_BUS_ADDRESS="unix:path=$CFI_BUS" systemd-run --user --wait --pipe --collect \
  -p PrivateUsers=yes -p ProtectSystem=strict -p ProtectHome=read-only \
  -p PrivateTmp=yes -p NoNewPrivileges=yes \
  -p ReadWritePaths=/var/lib/cfi-aqm-analytics-lock -- \
  /var/lib/cfi-aqm-preflight/<FIX04_COMMIT>/secure_pipeline_lock.py \
  --lock "$LOCK" --service-user cfi-aqm check
```

Record sanitized `uid_map`, host and namespace lock UID, attestation check result, service/timer states, and pending jobs. No `init`, `run`, timer start/stop, daemon reload, collector command, or evidence verification command belongs in the read-only preflight.

## Owner-authorized production deployment

Deployment remains separate from the read-only preflight. It requires owner approval for the exact full commit, the temporary analytics pause, and automatic in-script recovery. It retains the existing FIX03 transition gate, lock, snapshots, and recovery procedure.

```sh
PROJECT_DIR=/root/cfi-aqm-viz002-fix04/repo/gfo-analytics/cfi-air-quality-monitor
sudo bash "$PROJECT_DIR/deploy/grafana-admin-viz002-deploy.sh" \
  "$PROJECT_DIR" <FIX04_COMMIT> \
  --owner-approved-pause --owner-approved-auto-recovery
```

The deployment initializes the attestation from the host namespace before switching the service helper, then installs the FIX04 helper while the timer is stopped and the effective transition gate is installed. Do not run this command until the owner separately approves it.

## Owner-authorized rollback

Rollback also requires separate explicit approval. It restores the verified FIX03 application snapshot but retains the namespace-safe lock helper and current attestation; the old lock helper is never restored.

```sh
PROJECT_DIR=/root/cfi-aqm-viz002-fix04/repo/gfo-analytics/cfi-air-quality-monitor
sudo bash "$PROJECT_DIR/deploy/grafana-admin-viz002-rollback.sh" \
  "$PROJECT_DIR" <FIX04_COMMIT> <SNAPSHOT_ID> \
  --owner-approved-rollback --owner-approved-pause
```

Do not run rollback just because a preflight or postflight check fails. Preserve the recovery snapshot and request owner-directed action.

## FIX05 GID-map correction

The attestation parent is `/var/lib`, host `root:root` mode `0755`. FIX05 compares its observed GID to the namespace representation derived from `/proc/self/gid_map`. If the attested host GID is outside every mapped parent-GID range, the expected observed value is read from `/proc/sys/kernel/overflowgid`; no fixed overflow GID is accepted universally. The direct host map `0 0 4294967295` therefore preserves GID 0, while the confirmed service map `1001 1001 1` represents host GID 0 as overflow GID 65534. UID, inode, device, owner, ctime, link-count, and mode checks are unchanged.

The deployment command must use the full SHA of the root-controlled clean FIX05 checkout. Resolve it before approval and pass it unchanged:

```sh
PROJECT_DIR=/root/cfi-aqm-viz002-fix05/repo/gfo-analytics/cfi-air-quality-monitor
FIX05_COMMIT="$(sudo git -C /root/cfi-aqm-viz002-fix05/repo rev-parse HEAD)"
sudo bash "$PROJECT_DIR/deploy/grafana-admin-viz002-deploy.sh" \
  "$PROJECT_DIR" "$FIX05_COMMIT" \
  --owner-approved-pause --owner-approved-auto-recovery
```

This command is prepared only. FIX05 does not authorize production deployment; obtain separate owner approval before running it.
