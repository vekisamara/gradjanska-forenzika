#!/usr/bin/env python3
"""Atomic file operations performed by the FIX02 scripts while holding lock."""
from __future__ import annotations

import argparse
import json
import os
import pwd
import stat
import shutil
import subprocess
import tempfile
from pathlib import Path

LIB = Path("/usr/local/lib/cfi-aqm")
DASH = Path("/etc/grafana/provisioned-dashboards/cfi-aqm")
UNIT = Path("/etc/systemd/user/cfi-aqm-analytics-pipeline.service")
UNITS = (
    "cfi-aqm-analytics-pipeline.service",
    "cfi-aqm-snapshot.service",
    "cfi-aqm-analytics-sync.service",
)
SERVICE = "cfi-aqm"


def require_inherited_lock() -> None:
    if os.environ.get("CFI_AQM_MAINTENANCE_GATE") == "1":
        return
    fd = int(os.environ["CFI_AQM_PIPELINE_LOCK_FD"])
    os.fstat(fd)


def user_env() -> dict[str, str]:
    account = pwd.getpwnam(SERVICE)
    runtime = f"/run/user/{account.pw_uid}"
    return os.environ | {
        "XDG_RUNTIME_DIR": runtime,
        "DBUS_SESSION_BUS_ADDRESS": f"unix:path={runtime}/bus",
    }


def user_command(binary: str, *args: str) -> str:
    env = user_env()
    result = subprocess.run(["/usr/bin/sudo", "-u", SERVICE, "env", f"XDG_RUNTIME_DIR={env['XDG_RUNTIME_DIR']}", f"DBUS_SESSION_BUS_ADDRESS={env['DBUS_SESSION_BUS_ADDRESS']}", binary, *args], check=True, text=True, capture_output=True)
    return result.stdout


def user_systemctl(*args: str) -> str:
    return user_command("/usr/bin/systemctl", "--user", *args)


def show_properties(unit: str) -> dict[str, str]:
    raw = user_systemctl("show", unit, "--property=LoadState", "--property=FragmentPath", "--property=UnitFileState", "--property=DropInPaths", "--property=ExecCondition")
    return dict(line.split("=", 1) for line in raw.splitlines() if "=" in line)


def fsync_dir(path: Path) -> None:
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try: os.fsync(fd)
    finally: os.close(fd)


def gate_paths(state: Path) -> tuple[Path, list[Path], list[Path]]:
    marker = Path(f"/run/cfi-aqm-viz002-{state.name}.gate")
    paths = [Path("/etc/systemd/user") / unit for unit in UNITS]
    dropdirs = [Path(str(path) + ".d") for path in paths]
    return marker, paths, dropdirs


def install_gate(state: Path) -> None:
    """Install a temporary last-ordered ExecCondition gate without replacing units."""
    marker, units, dropdirs = gate_paths(state)
    record_path = state / "transition-gate.json"
    if record_path.exists() or marker.exists() or marker.is_symlink():
        raise RuntimeError("transition gate or marker already exists; preserving prior state")
    unit_paths = [Path(x) for x in user_command("/usr/bin/systemd-analyze", "--user", "unit-paths").splitlines() if x]
    baseline = {}
    dirs_created = []
    for name, path, dropdir in zip(UNITS, units, dropdirs):
        st = path.lstat()
        props = show_properties(name)
        if (not stat.S_ISREG(st.st_mode) or st.st_uid != 0
                or props.get("LoadState") != "loaded" or props.get("FragmentPath") != str(path)
                or props.get("UnitFileState") == "masked"):
            raise RuntimeError(f"unexpected pre-gate state for {name}: {props}")
        baseline[name] = {key: props.get(key, "") for key in ("LoadState", "FragmentPath", "UnitFileState")}
        if dropdir.is_symlink(): raise RuntimeError(f"drop-in directory is a symlink: {dropdir}")
        if dropdir.exists():
            ds = dropdir.lstat()
            if not stat.S_ISDIR(ds.st_mode) or ds.st_uid != 0 or ds.st_mode & 0o022:
                raise RuntimeError(f"drop-in directory is not root-controlled: {dropdir}")
        else:
            dropdir.mkdir(mode=0o755); os.chown(dropdir, 0, 0); os.chmod(dropdir, 0o755)
            dirs_created.append(str(dropdir))

    suffix = f"-cfi-aqm-transition-{state.name}.conf"
    prefix = "z" * 96
    while True:
        gate_name = prefix + suffix
        existing = []
        for unit in UNITS:
            for base in unit_paths:
                d = base / f"{unit}.d"
                if d.is_dir() and not d.is_symlink():
                    existing.extend(p.name for p in d.iterdir() if p.name.endswith(".conf"))
        if not any(name >= gate_name for name in existing): break
        prefix += "z" * 32
        if len(prefix) + len(suffix) > 240:
            raise RuntimeError("cannot order transition gate last without shadowing an existing override")
    gate_files = [d / gate_name for d in dropdirs]
    if any(p.exists() or p.is_symlink() for p in gate_files):
        raise RuntimeError("transition gate file already exists; preserving it")

    condition = f"/usr/bin/test ! -e {marker}"
    gate_entries = [{"name": n, "path": str(p), "dev": None, "ino": None,
                     "content": f"[Service]\nExecCondition={condition}\n"}
                    for n, p in zip(UNITS, gate_files)]
    record = {"marker": str(marker), "units": gate_entries,
              "directories_created": dirs_created, "baseline": baseline}
    record_path.write_text(json.dumps(record, sort_keys=True) + "\n", encoding="utf-8")
    os.chmod(record_path, 0o600); fsync_dir(state)
    fd = os.open(marker, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600)
    try: os.write(fd, (state.name + "\n").encode()); os.fsync(fd)
    finally: os.close(fd)
    os.chown(marker, 0, 0); os.chmod(marker, 0o600)
    marker_stat = marker.lstat()
    record["marker_dev"] = marker_stat.st_dev
    record["marker_ino"] = marker_stat.st_ino
    temp_record = state / ".transition-gate.json.new"
    temp_record.write_text(json.dumps(record, sort_keys=True) + "\n", encoding="utf-8")
    os.chmod(temp_record, 0o600); os.replace(temp_record, record_path); fsync_dir(state)

    # Gate the pipeline entry first, then its child units. Reload after every
    # insertion so each effective condition is proven before moving on.
    ordered = sorted(gate_entries, key=lambda item: item["name"] != "cfi-aqm-analytics-pipeline.service")
    for item in ordered:
        path = Path(item["path"])
        temp_path = path.parent / f".{path.name}.{os.getpid()}.new"
        fd = os.open(temp_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600)
        try:
            content = memoryview(item["content"].encode())
            while content:
                content = content[os.write(fd, content):]
            os.fchown(fd, 0, 0); os.fchmod(fd, 0o644); os.fsync(fd)
        finally: os.close(fd)
        try:
            os.link(temp_path, path, follow_symlinks=False)
        except FileExistsError:
            temp_path.unlink(missing_ok=True)
            raise RuntimeError(f"transition gate file appeared concurrently; preserving it: {path}")
        temp_path.unlink(); fsync_dir(path.parent)
        fs = path.lstat(); item["dev"] = fs.st_dev; item["ino"] = fs.st_ino
        temp_record = state / ".transition-gate.json.new"
        temp_record.write_text(json.dumps(record, sort_keys=True) + "\n", encoding="utf-8")
        os.chmod(temp_record, 0o600); os.replace(temp_record, record_path); fsync_dir(state)
        user_systemctl("daemon-reload")
        props = show_properties(item["name"])
        if (props.get("LoadState") != baseline[item["name"]]["LoadState"]
                or props.get("FragmentPath") != baseline[item["name"]]["FragmentPath"]
                or props.get("UnitFileState") != baseline[item["name"]]["UnitFileState"]
                or str(path) not in props.get("DropInPaths", "")
                or marker.name not in props.get("ExecCondition", "")):
            raise RuntimeError(f"effective transition gate not loaded for {item['name']}: {props}")


def remove_gate(state: Path) -> None:
    record_path = state / "transition-gate.json"
    if not record_path.exists(): return
    rs = record_path.lstat()
    if not stat.S_ISREG(rs.st_mode) or rs.st_uid != 0 or stat.S_IMODE(rs.st_mode) != 0o600:
        raise RuntimeError("unsafe transition gate record")
    record = json.loads(record_path.read_text(encoding="utf-8"))
    marker = Path(record["marker"])
    if not marker.exists() or marker.is_symlink():
        raise RuntimeError("transition marker is missing or replaced; preserving transition gate")
    ms = marker.lstat()
    if (not stat.S_ISREG(ms.st_mode) or ms.st_uid != 0
            or stat.S_IMODE(ms.st_mode) != 0o600
            or (ms.st_dev, ms.st_ino) != (record["marker_dev"], record["marker_ino"])
            or marker.read_text(encoding="utf-8") != state.name + "\n"):
        raise RuntimeError("transition marker changed unexpectedly; preserving it")
    for item in record["units"]:
        path = Path(item["path"])
        if not path.exists() and not path.is_symlink():
            if item["dev"] is not None:
                raise RuntimeError(f"transition gate disappeared unexpectedly; preserving remaining gates: {path}")
            continue
        fs = path.lstat()
        inode_ok = item["dev"] is None or (fs.st_dev, fs.st_ino) == (item["dev"], item["ino"])
        if not stat.S_ISREG(fs.st_mode) or fs.st_uid != 0 or not inode_ok or path.read_text(encoding="utf-8") != item["content"]:
            raise RuntimeError(f"transition gate changed unexpectedly; preserving it: {path}")
    for item in record["units"]:
        path = Path(item["path"])
        if path.exists() or path.is_symlink(): path.unlink(); fsync_dir(path.parent)
    user_systemctl("daemon-reload")
    marker.unlink()
    for directory in record["directories_created"]:
        try: Path(directory).rmdir()
        except OSError: pass
    record_path.unlink(); fsync_dir(state)
    for name, baseline in record["baseline"].items():
        props = show_properties(name)
        for key in ("LoadState", "FragmentPath", "UnitFileState"):
            if props.get(key, "") != baseline[key]:
                raise RuntimeError(f"systemd state for {name} did not restore: {props}")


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


def install(project: Path, state: Path, recovery: Path) -> None:
    require_inherited_lock()
    # Install the imported lock module before publishing a runner that imports it.
    atomic_install(project / "deploy/secure_pipeline_lock.py", LIB / "secure_pipeline_lock.py")
    atomic_install(project / "deploy/viz002_admin_phase.py", LIB / "viz002_admin_phase.py")
    atomic_install(project / "deploy/measurement-contract-v0.2.csv", LIB / "measurement-contract-v0.2.csv")
    atomic_install(project / "deploy/sync_analytics.py", LIB / "sync_analytics.py")
    atomic_install(project / "deploy/run_analytics_pipeline.py", LIB / "run_analytics_pipeline.py")
    # The service remains gated until analytics validation has completed.
    atomic_install(project / "deploy/cfi-aqm-analytics-pipeline.service", state / "candidate-pipeline-unit")


def release_new(project: Path, state: Path, recovery: Path) -> None:
    require_inherited_lock()
    atomic_install(state / "candidate-pipeline-unit", UNIT)
    remove_gate(state)


def restore(state: Path, recovery: Path) -> None:
    require_inherited_lock()
    sys_path = str(recovery.parent)
    import sys
    sys.path.insert(0, sys_path)
    import grafana_config_recovery as gr
    # Keep the namespace-safe lock helper during every recovery path. Restoring
    # the FIX03 helper would reintroduce the confirmed overflow-UID failure.
    atomic_install(Path(__file__).resolve().parent / "secure_pipeline_lock.py", LIB / "secure_pipeline_lock.py")
    entries = (
        ("sync-script", LIB / "sync_analytics.py"),
        ("pipeline-runner", LIB / "run_analytics_pipeline.py"),
        ("admin-phase", LIB / "viz002_admin_phase.py"),
        ("measurement-contract", LIB / "measurement-contract-v0.2.csv"),
        ("dashboards", DASH),
        ("snapshot-unit", Path("/etc/systemd/user/cfi-aqm-snapshot.service")),
        ("sync-unit", Path("/etc/systemd/user/cfi-aqm-analytics-sync.service")),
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
    remove_gate(state)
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
    parser.add_argument("action", choices=("gate", "ungate", "install", "release-new", "restore", "publish"))
    parser.add_argument("project", type=Path)
    parser.add_argument("state", type=Path)
    parser.add_argument("recovery", type=Path)
    args = parser.parse_args()
    if args.action == "gate": install_gate(args.state)
    elif args.action == "ungate": remove_gate(args.state)
    elif args.action == "install": install(args.project, args.state, args.recovery)
    elif args.action == "release-new": release_new(args.project, args.state, args.recovery)
    elif args.action == "restore": restore(args.state, args.recovery)
    else: publish(args.project, args.recovery)


if __name__ == "__main__":
    main()
