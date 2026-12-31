#!/usr/bin/env python3
"""Runtime acceptance for the host-attested lock under PrivateUsers=yes.

Run as the service account in its active user manager against an administrator-
prepared disposable root-owned lock directory. The test creates transient units
only; the fixture's lock and attestation are read-only during this test.
"""
from __future__ import annotations

import argparse
import os
import pwd
import subprocess
import sys
import time
import uuid
from pathlib import Path


def invoke(argv: list[str], *, check: bool = True) -> subprocess.CompletedProcess[str]:
    return subprocess.run(argv, text=True, stdout=subprocess.PIPE,
                          stderr=subprocess.STDOUT, check=check)


def systemd_user(*args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    return invoke(["systemd-run", "--user", *args], check=check)


def unit_prefix(lock_dir: Path) -> list[str]:
    return ["--wait", "--pipe", "--collect", "--property=PrivateUsers=yes",
            "--property=ProtectSystem=strict", "--property=ProtectHome=read-only",
            "--property=PrivateTmp=yes", "--property=NoNewPrivileges=yes",
            f"--property=ReadWritePaths={lock_dir}"]


def run_namespace(helper: Path, lock: Path, service: str, command: list[str],
                  check: bool = True) -> subprocess.CompletedProcess[str]:
    unit = "cfi-aqm-lock-test-" + uuid.uuid4().hex[:12]
    return systemd_user(*unit_prefix(lock.parent), f"--unit={unit}", "--",
                        sys.executable, str(helper), "--lock", str(lock), "--service-user", service, *command,
                        check=check)


def wait_active(unit: str) -> None:
    end = time.monotonic() + 10
    while time.monotonic() < end:
        r = invoke(["systemctl", "--user", "show", unit, "--property=ActiveState", "--value"], check=False)
        if r.stdout.strip() == "active":
            return
        time.sleep(0.05)
    raise AssertionError(f"transient lock-holder unit did not become active: {unit}")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--helper", type=Path, required=True)
    parser.add_argument("--lock", type=Path, required=True)
    parser.add_argument("--service-user", default="cfi-aqm")
    args = parser.parse_args()
    helper = args.helper.resolve(strict=True)
    lock = args.lock.resolve(strict=True)
    account = pwd.getpwnam(args.service_user)
    if os.getuid() != account.pw_uid:
        raise SystemExit(f"run as {args.service_user} (uid {account.pw_uid})")
    if not os.environ.get("XDG_RUNTIME_DIR") or not (Path(os.environ["XDG_RUNTIME_DIR"]) / "bus").is_socket():
        raise SystemExit("active systemd user-manager bus is required")
    if lock.stat().st_uid != 0:
        raise SystemExit("fixture must be verified host-root-owned outside PrivateUsers namespace")
    if lock.stat().st_gid != account.pw_gid or lock.stat().st_mode & 0o777 != 0o440:
        raise SystemExit("fixture must be root:service-group 0440")

    # Reproduce FIX03's exact owner check inside the same hardened namespace.
    legacy = [sys.executable, "-c", (
        "import os,sys; p=sys.argv[1]; m=open('/proc/self/uid_map').read().strip().replace(chr(10),';'); "
        "u=os.stat(p).st_uid; print('uid_map='+m+' mapped_lock_uid='+str(u)); sys.exit(0 if u==0 else 71)"), str(lock)]
    old_unit = "cfi-aqm-lock-legacy-" + uuid.uuid4().hex[:12]
    old = systemd_user(*unit_prefix(lock.parent), f"--unit={old_unit}", "--", *legacy, check=False)
    overflow = int(Path("/proc/sys/kernel/overflowuid").read_text().strip())
    if old.returncode == 0 or f"mapped_lock_uid={overflow}" not in old.stdout:
        raise AssertionError(f"FIX03 overflow-UID failure was not reproduced: rc={old.returncode}\n{old.stdout}")

    good = run_namespace(helper, lock, args.service_user, ["check"])
    if "pipeline lock identity and access checks passed" not in good.stdout:
        raise AssertionError(f"namespace-safe validation did not report success:\n{good.stdout}")

    # A runtime namespace and an unnamespaced host-context invocation share the
    # same flock inode. Exercise both acquisition orders and require serialization.
    first_unit = "cfi-aqm-lock-runtime-" + uuid.uuid4().hex[:10]
    start = time.monotonic()
    systemd_user("--no-block", "--collect", f"--unit={first_unit}",
                 "--property=PrivateUsers=yes", "--property=ProtectSystem=strict",
                 "--property=ProtectHome=read-only", "--property=PrivateTmp=yes",
                 "--property=NoNewPrivileges=yes", f"--property=ReadWritePaths={lock.parent}", "--",
                 sys.executable, str(helper), "--lock", str(lock), "--service-user", args.service_user,
                 "run", "--", "/usr/bin/sleep", "0.65")
    wait_active(first_unit)
    host = subprocess.run([sys.executable, str(helper), "--lock", str(lock), "--service-user", args.service_user,
                           "run", "--", "/usr/bin/sleep", "0.05"], text=True,
                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT, check=False)
    elapsed_runtime_first = time.monotonic() - start
    if host.returncode or elapsed_runtime_first < 0.45:
        raise AssertionError(f"host-context contender was not excluded by runtime lock: elapsed={elapsed_runtime_first:.3f}s output={host.stdout}")

    start = time.monotonic()
    host_holder = subprocess.Popen([sys.executable, str(helper), "--lock", str(lock), "--service-user", args.service_user,
                                    "run", "--", "/usr/bin/sleep", "0.65"],
                                   stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    time.sleep(0.12)
    second = run_namespace(helper, lock, args.service_user, ["run", "--", "/usr/bin/sleep", "0.05"])
    host_out, _ = host_holder.communicate(timeout=5)
    elapsed_host_first = time.monotonic() - start
    if host_holder.returncode or second.returncode or elapsed_host_first < 0.45:
        raise AssertionError(f"runtime contender was not excluded by host-context lock: elapsed={elapsed_host_first:.3f}s host={host_out} runtime={second.stdout}")

    print("PASS: FIX03 overflow-UID check reproduced; attested lock check passed in PrivateUsers=yes; runtime and host-context invocations serialized in both acquisition orders")
    print(old.stdout.strip())
    print(good.stdout.strip())


if __name__ == "__main__":
    main()
