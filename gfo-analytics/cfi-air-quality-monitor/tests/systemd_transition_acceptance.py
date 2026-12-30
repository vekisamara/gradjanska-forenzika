#!/usr/bin/env python3
"""Exercise mask precedence and transition gating in a disposable user unit.

Requires an active systemd user manager. Only unique cfi-aqm-viz002-probe-* files
are created below the invoking user's config/runtime paths and removed on exit.
"""
from __future__ import annotations

import os
import subprocess
import tempfile
import time
from pathlib import Path


def run(*args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["systemctl", "--user", *args], text=True,
                      stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=check)


def wait_for(predicate, label: str, timeout: float = 8.0) -> None:
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if predicate():
            return
        time.sleep(0.1)
    raise AssertionError(f"timed out waiting for {label}")


def props(unit: str) -> dict[str, str]:
    result = run("show", unit, "--property=LoadState", "--property=FragmentPath",
                 "--property=UnitFileState", "--property=DropInPaths")
    return dict(line.split("=", 1) for line in result.stdout.splitlines() if "=" in line)


def count(path: Path) -> int:
    return len(path.read_text().splitlines()) if path.exists() else 0


def no_probe_jobs(service: str, timer: str) -> bool:
    jobs = run("list-jobs", "--no-legend", "--no-pager").stdout
    return not any(line.split()[1:2] and line.split()[1] in {service, timer}
                   for line in jobs.splitlines())


def main() -> None:
    if not os.environ.get("XDG_RUNTIME_DIR"):
        raise SystemExit("XDG_RUNTIME_DIR is required")
    probe = f"cfi-aqm-viz002-probe-{os.getpid()}"
    service = f"{probe}.service"
    timer = f"{probe}.timer"
    config = Path(os.environ.get("XDG_CONFIG_HOME", str(Path.home() / ".config"))) / "systemd/user"
    runtime = Path(os.environ["XDG_RUNTIME_DIR"]) / "systemd/user"
    control = Path(os.environ["XDG_RUNTIME_DIR"]) / "systemd/user.control"
    unit_file = config / service
    timer_file = config / timer
    override_dir = config / f"{service}.d"
    override_file = override_dir / "zzzzzzzz-cfi-aqm-viz002-gate.conf"
    shadow_mask = runtime / service
    control_mask = control / service
    config.mkdir(parents=True, exist_ok=True)
    runtime.mkdir(parents=True, exist_ok=True)
    control.mkdir(parents=True, exist_ok=True)
    if any(p.exists() or p.is_symlink() for p in (unit_file, timer_file, override_file, shadow_mask, control_mask)):
        raise SystemExit("unique test path already exists; refusing to overwrite")

    with tempfile.TemporaryDirectory(prefix="cfi-aqm-systemd-transition-") as temp:
        sentinel = Path(temp) / "starts"
        marker = Path(temp) / "gate"
        unit_file.write_text("[Unit]\nDescription=Disposable CFI AQM transition probe\n[Service]\nType=oneshot\nExecStart=/bin/sh -c 'echo run >> " + str(sentinel) + "'\n")
        timer_file.write_text("[Unit]\nDescription=Disposable CFI AQM transition probe timer\n[Timer]\nOnActiveSec=1s\nAccuracySec=100ms\nUnit=" + service + "\n[Install]\nWantedBy=default.target\n")
        try:
            run("daemon-reload")
            initial = props(service)
            assert initial["LoadState"] == "loaded", initial
            assert initial["FragmentPath"] == str(unit_file), initial
            assert run("start", service).returncode == 0
            wait_for(lambda: count(sentinel) == 1, "initial manual service start")

            # Demonstrate that the lower-priority runtime symlink is shadowed.
            shadow_mask.symlink_to("/dev/null")
            run("daemon-reload")
            shadowed = props(service)
            assert shadowed["LoadState"] == "loaded", shadowed
            assert shadowed["FragmentPath"] == str(unit_file), shadowed
            assert run("start", service).returncode == 0
            wait_for(lambda: count(sentinel) == 2, "start despite shadowed runtime mask")

            shadow_mask.unlink()
            override_dir.mkdir()
            marker.touch()
            override_file.write_text("[Service]\nExecCondition=/usr/bin/test ! -e " + str(marker) + "\n")
            run("daemon-reload")
            gated = props(service)
            assert gated["LoadState"] == "loaded", gated
            assert gated["FragmentPath"] == str(unit_file), gated
            assert str(override_file) in gated.get("DropInPaths", ""), gated
            assert gated["UnitFileState"] == initial["UnitFileState"], gated

            # Both explicit starts and timer-triggered starts reach systemd but
            # the appended ExecCondition prevents the service body from running.
            before = count(sentinel)
            run("start", service)
            assert count(sentinel) == before, "gated manual start executed service body"
            run("start", timer)
            time.sleep(2.5)
            assert count(sentinel) == before, "gated timer start executed service body"
            assert no_probe_jobs(service, timer), "pending service or timer job remained after gated attempts"
            run("stop", timer, check=False)

            override_file.unlink(); override_dir.rmdir(); marker.unlink()
            run("daemon-reload")
            restored = props(service)
            assert restored["LoadState"] == initial["LoadState"], restored
            assert restored["FragmentPath"] == initial["FragmentPath"], restored
            assert restored["UnitFileState"] == initial["UnitFileState"], restored
            run("start", timer)
            wait_for(lambda: count(sentinel) > before, "timer service after gate removal")
            run("stop", timer, check=False)
            assert no_probe_jobs(service, timer), "pending service or timer job remained after restoration"
            print(f"PASS: shadowed mask properties={shadowed}; effective gate properties={gated}; restored properties={restored}; pending probe jobs=none; manual/timer starts blocked during gate; timer service ran after gate removal")
        finally:
            run("stop", timer, check=False)
            for path in (override_file, shadow_mask, control_mask, timer_file, unit_file):
                if path.is_symlink() or path.is_file():
                    path.unlink()
            try:
                override_dir.rmdir()
            except OSError:
                pass
            run("daemon-reload", check=False)


if __name__ == "__main__":
    main()
