#!/usr/bin/env python3
"""Atomic file operations performed by the FIX02 scripts while holding lock."""
from __future__ import annotations

import argparse
import os
import pwd
import shutil
import subprocess
import tempfile
from pathlib import Path

LIB = Path("/usr/local/lib/cfi-aqm")
DASH = Path("/etc/grafana/provisioned-dashboards/cfi-aqm")
UNIT = Path("/etc/systemd/user/cfi-aqm-analytics-pipeline.service")
SERVICE = "cfi-aqm"


def require_inherited_lock() -> None:
    if os.environ.get("CFI_AQM_MAINTENANCE_GATE") == "1":
        return
    fd = int(os.environ["CFI_AQM_PIPELINE_LOCK_FD"])
    os.fstat(fd)


def user_systemctl(*args: str) -> None:
    account = pwd.getpwnam(SERVICE)
    runtime = f"/run/user/{account.pw_uid}"
    env = os.environ | {
        "XDG_RUNTIME_DIR": runtime,
        "DBUS_SESSION_BUS_ADDRESS": f"unix:path={runtime}/bus",
    }
    subprocess.run(["/usr/bin/sudo", "-u", SERVICE, "env", *[f"{k}={v}" for k, v in env.items() if k in ("XDG_RUNTIME_DIR", "DBUS_SESSION_BUS_ADDRESS")], "/usr/bin/systemctl", "--user", *args], check=True)


def atomic_install(source: Path, destination: Path, mode: int = 0o644) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix=f".{destination.name}.", suffix=".new", dir=destination.parent)
    stage = Path(name)
    try:
        with os.fdopen(fd, "wb") as output, source.open("rb") as input_file:
            shutil.copyfileobj(input_file, output)
            output.flush(); os.fsync(output.fileno())
        os.chown(stage, 0, 0); os.chmod(stage, mode)
        os.replace(stage, destination)
        parentfd = os.open(destination.parent, os.O_RDONLY | os.O_DIRECTORY)
        try: os.fsync(parentfd)
        finally: os.close(parentfd)
    finally:
        stage.unlink(missing_ok=True)


def install(project: Path, recovery: Path) -> None:
    require_inherited_lock()
    # Install the imported lock module before publishing a runner that imports it.
    atomic_install(project / "deploy/secure_pipeline_lock.py", LIB / "secure_pipeline_lock.py")
    atomic_install(project / "deploy/viz002_admin_phase.py", LIB / "viz002_admin_phase.py")
    atomic_install(project / "deploy/measurement-contract-v0.2.csv", LIB / "measurement-contract-v0.2.csv")
    atomic_install(project / "deploy/sync_analytics.py", LIB / "sync_analytics.py")
    atomic_install(project / "deploy/run_analytics_pipeline.py", LIB / "run_analytics_pipeline.py")
    # The unit is last so any manager reload sees all required executable files.
    atomic_install(project / "deploy/cfi-aqm-analytics-pipeline.service", UNIT)
    user_systemctl("daemon-reload")


def restore(state: Path, recovery: Path) -> None:
    require_inherited_lock()
    sys_path = str(recovery.parent)
    import sys
    sys.path.insert(0, sys_path)
    import grafana_config_recovery as gr
    entries = (
        ("sync-script", LIB / "sync_analytics.py"),
        ("pipeline-runner", LIB / "run_analytics_pipeline.py"),
        ("lock-helper", LIB / "secure_pipeline_lock.py"),
        ("admin-phase", LIB / "viz002_admin_phase.py"),
        ("measurement-contract", LIB / "measurement-contract-v0.2.csv"),
        ("dashboards", DASH),
        ("pipeline-unit", UNIT),
    )
    failures = []
    for key, destination in entries:
        try:
            gr.restore(destination, state, key)
        except Exception as exc:
            failures.append(f"{key}: {exc}")
    if failures:
        raise RuntimeError("recovery failed: " + "; ".join(failures))
    user_systemctl("daemon-reload")


def publish(project: Path, recovery: Path) -> None:
    require_inherited_lock()
    import sys
    sys.path.insert(0, str(recovery.parent))
    import grafana_config_recovery as gr
    DASH.parent.mkdir(parents=True, exist_ok=True)
    stage = Path(tempfile.mkdtemp(prefix=".cfi-aqm-viz002.", dir=DASH.parent))
    try:
        os.chown(stage, 0, __import__("grp").getgrnam("grafana").gr_gid); os.chmod(stage, 0o750)
        for name in ("air-quality-overview", "borik-eko-toplane", "data-integrity-monitoring"):
            atomic_install(project / f"grafana/dashboards/{name}.json", stage / f"{name}.json", 0o640)
            os.chown(stage / f"{name}.json", 0, __import__("grp").getgrnam("grafana").gr_gid)
        gr.atomic_publish(stage, DASH)
    finally:
        if stage.exists(): shutil.rmtree(stage)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=("install", "restore", "publish"))
    parser.add_argument("project", type=Path)
    parser.add_argument("state", type=Path)
    parser.add_argument("recovery", type=Path)
    args = parser.parse_args()
    if args.action == "install": install(args.project, args.recovery)
    elif args.action == "restore": restore(args.state, args.recovery)
    else: publish(args.project, args.recovery)


if __name__ == "__main__":
    main()
