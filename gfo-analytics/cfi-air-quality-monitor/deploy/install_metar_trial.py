#!/usr/bin/env python3
"""Install or roll back the bounded METAR trial; writes only when --activate is supplied."""
from __future__ import annotations

import argparse
import datetime as dt
import grp
import hashlib
import json
import os
import pwd
import re
import shutil
import sqlite3
import subprocess
import tempfile
from pathlib import Path
from urllib.parse import quote

APP = Path("/opt/cfi-aqm-metar-reference")
CONFIG = Path("/etc/cfi-aqm-meteo/config.json")
EVIDENCE = Path("/var/lib/cfi-aqm-meteo")
UNIT_DIR = Path("/etc/systemd/system")
UNIT_NAMES = ("cfi-aqm-metar-collect.service", "cfi-aqm-metar-collect.timer",
              "cfi-aqm-metar-trial-expire.service", "cfi-aqm-metar-trial-expire.timer")
CODE_FILES = ("deploy/run_metar_reference.py", "deploy/metar_trial_summary.py",
              "deploy/metar_trial_control.py", "src/cfi_aqm_sources/__init__.py",
              "src/cfi_aqm_sources/adapter.py", "src/cfi_aqm_sources/metar.py",
              "src/cfi_aqm_sources/purpleair.py", "src/cfi_aqm_sources/reference_store.py")
UNIT_FILES = ("deploy/cfi-aqm-metar-collect.service", "deploy/cfi-aqm-metar-collect.timer",
              "deploy/cfi-aqm-metar-trial-expire.service")
UTC = dt.timezone.utc


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def verify_manifest(payload: Path) -> None:
    manifest = payload / "deploy/met003-payload.sha256"
    if not manifest.is_file():
        raise ValueError("payload checksum manifest is missing")
    verified = set()
    for line in manifest.read_text(encoding="ascii").splitlines():
        if not line.strip():
            continue
        expected, relative = line.split(None, 1)
        relative = relative.lstrip(" *")
        candidate = (payload / relative).resolve()
        if payload.resolve() not in candidate.parents or not candidate.is_file():
            raise ValueError(f"payload path is missing or escapes checkout: {relative}")
        if sha256(candidate) != expected:
            raise ValueError(f"payload checksum mismatch: {relative}")
        verified.add(relative)
    required = set(CODE_FILES) | set(UNIT_FILES) | {"deploy/cfi-aqm-metar-trial-expire.timer.in"}
    required.add("deploy/install_metar_trial.py")
    missing = sorted(required - verified)
    if missing:
        raise ValueError(f"required payload entries missing from checksum manifest: {missing}")


def verify_payload_units(payload: Path) -> None:
    with tempfile.TemporaryDirectory(prefix="cfi-met003-units-") as directory:
        temp = Path(directory)
        static = (*UNIT_FILES, "deploy/cfi-aqm-metar-collect.timer")
        names = []
        for relative in static:
            name = Path(relative).name
            target = temp / name
            shutil.copyfile(payload / relative, target)
            names.append(str(target))
        template = (payload / "deploy/cfi-aqm-metar-trial-expire.timer.in").read_text(encoding="utf-8")
        rendered = template.replace("__TRIAL_EXPIRES_AT_UTC__", "2030-01-01 00:00:00 UTC")
        expiry = temp / "cfi-aqm-metar-trial-expire.timer"
        expiry.write_text(rendered, encoding="utf-8")
        names.append(str(expiry))
        result = subprocess.run(["/usr/bin/systemd-analyze", "verify", *names],
                                check=False, capture_output=True, text=True)
        if result.returncode:
            raise ValueError(f"payload systemd units fail syntax validation: {result.stderr.strip()}")


def verify_existing_evidence(payload: Path) -> None:
    import sys
    sys.path.insert(0, str(payload / "src"))
    from cfi_aqm_sources.reference_store import ReferenceStore
    evidence = ReferenceStore.verify_readonly(EVIDENCE)
    if evidence["status"] != "PASS":
        raise ValueError(f"existing reference evidence did not pass read-only verification: {evidence}")
    gate_path = EVIDENCE / "request-gate.sqlite3"
    if gate_path.is_symlink() or not gate_path.is_file():
        raise ValueError("existing persistent request-gate database is missing or unsafe")
    uri = f"file:{quote(str(gate_path), safe='/')}?mode=ro"
    try:
        con = sqlite3.connect(uri, uri=True, timeout=10)
        try:
            con.execute("PRAGMA query_only=ON")
            if con.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                raise ValueError("request-gate integrity check failed")
            con.execute("SELECT count(*) FROM metar_request").fetchone()
        finally:
            con.close()
    except sqlite3.Error as exc:
        raise ValueError(f"request-gate cannot be read safely: {type(exc).__name__}") from exc


def verify_no_sudo(user: pwd.struct_passwd) -> None:
    supplementary = os.getgrouplist(user.pw_name, user.pw_gid)
    for group_name in ("sudo", "wheel"):
        try:
            group_id = grp.getgrnam(group_name).gr_gid
        except KeyError:
            continue
        if group_id in supplementary:
            raise ValueError(f"cfi-meteo must not belong to {group_name}")
    sudo = Path("/usr/bin/sudo")
    if sudo.exists():
        result = subprocess.run([str(sudo), "-n", "-l", "-U", user.pw_name],
                                check=False, capture_output=True, text=True)
        if re.search(r"(?m)^\s*\([^\n]+\)\s+", result.stdout):
            raise ValueError("cfi-meteo has an explicit sudo command grant")
        if result.returncode not in (0, 1):
            raise ValueError("could not verify cfi-meteo sudo policy")


def verify_installed_units() -> None:
    result = subprocess.run(["/usr/bin/systemd-analyze", "verify", *[str(UNIT_DIR / name) for name in UNIT_NAMES]],
                            check=False, capture_output=True, text=True)
    if result.returncode:
        raise RuntimeError(f"systemd unit validation failed: {result.stderr.strip()}")


def atomic_config_write(config: dict[str, object]) -> None:
    data = (json.dumps(config, indent=2, sort_keys=True) + "\n").encode("utf-8")
    fd, temp_name = tempfile.mkstemp(prefix=".metar-config-", dir=CONFIG.parent)
    try:
        os.fchmod(fd, 0o640)
        os.fchown(fd, 0, grp.getgrnam("cfi-meteo").gr_gid)
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp_name, CONFIG)
        dir_fd = os.open(CONFIG.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(dir_fd)
        finally:
            os.close(dir_fd)
    finally:
        try:
            os.unlink(temp_name)
        except FileNotFoundError:
            pass


def install(payload: Path, backup_root: Path) -> Path:
    if os.geteuid() != 0:
        raise PermissionError("installer must run as root")
    backup_root = Path(backup_root)
    if backup_root.is_symlink() or (backup_root.exists() and backup_root.stat().st_uid != 0):
        raise ValueError("backup root must be a root-owned non-symlink path")
    verify_manifest(payload)
    user = pwd.getpwnam("cfi-meteo")
    if user.pw_uid == 0:
        raise ValueError("cfi-meteo must not be UID 0")
    if Path(user.pw_shell).name not in {"nologin", "false"}:
        raise ValueError("cfi-meteo must retain its non-interactive login shell")
    verify_no_sudo(user)
    if APP.stat().st_uid != 0:
        raise ValueError("existing application directory must remain root-owned")
    if not CONFIG.is_file() or CONFIG.is_symlink() or CONFIG.stat().st_uid != 0:
        raise ValueError("existing configuration must be a root-owned regular file")
    if not APP.is_dir() or APP.is_symlink() or not EVIDENCE.is_dir() or EVIDENCE.is_symlink():
        raise ValueError("existing application and evidence directories are required")
    original = json.loads(CONFIG.read_text(encoding="utf-8"))
    if original.get("live_enabled") is not False:
        raise ValueError("existing config must have live_enabled=false before trial preparation")
    if original.get("station_id") != "LQBK" or original.get("root") != str(EVIDENCE):
        raise ValueError("existing configuration must remain LQBK and use the current evidence root")
    if (original.get("interval_seconds") != 900 or original.get("max_calls_per_utc_day") != 96
            or original.get("history_hours") not in (2, 2.0)):
        raise ValueError("existing request limits must already be 900 seconds, 96/day and two hours")
    verify_existing_evidence(payload)
    if any(os.path.lexists(UNIT_DIR / name) for name in UNIT_NAMES):
        raise FileExistsError("a METAR trial unit already exists; refusing to replace it")
    verify_payload_units(payload)
    if subprocess.run(["/usr/bin/systemctl", "is-active", "--quiet", "cfi-aqm-metar-collect.service"], check=False).returncode == 0:
        raise ValueError("METAR acquisition service is already active")

    start = dt.datetime.now(UTC).replace(microsecond=0)
    end = start + dt.timedelta(hours=24)
    backup = backup_root / start.strftime("%Y%m%dT%H%M%SZ")
    backup_root.mkdir(parents=True, mode=0o700, exist_ok=True)
    os.chmod(backup_root, 0o700)
    backup.mkdir(parents=True, mode=0o700)
    shutil.copy2(CONFIG, backup / "config.json")
    app_backup = backup / "app"
    for relative in CODE_FILES:
        source = APP / relative.removeprefix("deploy/") if relative.startswith("deploy/") else APP / relative
        if source.is_symlink():
            raise ValueError(f"existing application target is a symlink: {source}")
        if source.is_file():
            dest = app_backup / source.relative_to(APP)
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, dest)
    (backup / "trial.json").write_text(json.dumps({"start_utc": start.isoformat(), "end_utc": end.isoformat()}, indent=2) + "\n")
    for relative in CODE_FILES:
        source_rel = relative.removeprefix("deploy/") if relative.startswith("deploy/") else relative
        source = payload / relative
        target = APP / source_rel
        if target.is_symlink() or (target.exists() and not target.is_file()):
            raise ValueError(f"application target is unsafe: {target}")
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target)
        os.chown(target, 0, 0)
        os.chmod(target, 0o755 if source_rel.endswith(".py") and source_rel.startswith("run_metar_reference") else 0o644)
    for relative in UNIT_FILES:
        target = UNIT_DIR / Path(relative).name
        shutil.copyfile(payload / relative, target)
        os.chown(target, 0, 0)
        os.chmod(target, 0o644)
    timer_text = (payload / "deploy/cfi-aqm-metar-trial-expire.timer.in").read_text(encoding="utf-8")
    deadline = end.strftime("%Y-%m-%d %H:%M:%S UTC")
    timer_text = timer_text.replace("__TRIAL_EXPIRES_AT_UTC__", deadline)
    if "__TRIAL_EXPIRES_AT_UTC__" in timer_text:
        raise ValueError("trial timer deadline replacement failed")
    expiry_timer = UNIT_DIR / "cfi-aqm-metar-trial-expire.timer"
    expiry_timer.write_text(timer_text, encoding="utf-8")
    os.chown(expiry_timer, 0, 0)
    os.chmod(expiry_timer, 0o644)

    verify_installed_units()
    pycache = Path(tempfile.mkdtemp(prefix="cfi-metar-pycache-"))
    try:
        subprocess.run(["/usr/bin/python3", "-m", "py_compile",
                        str(APP / "run_metar_reference.py"), str(APP / "metar_trial_summary.py"),
                        str(APP / "metar_trial_control.py")], check=True,
                       env={**os.environ, "PYTHONPYCACHEPREFIX": str(pycache)})
    finally:
        shutil.rmtree(pycache)

    original.update({"live_enabled": True, "trial_started_at_utc": start.isoformat(),
                     "trial_expires_at_utc": end.isoformat()})
    atomic_config_write(original)
    try:
        subprocess.run(["/usr/bin/systemctl", "daemon-reload"], check=True)
        subprocess.run(["/usr/bin/systemctl", "enable", "--now", "cfi-aqm-metar-trial-expire.timer"], check=True)
        subprocess.run(["/usr/bin/systemctl", "enable", "--now", "cfi-aqm-metar-collect.timer"], check=True)
    except Exception:
        original["live_enabled"] = False
        atomic_config_write(original)
        subprocess.run(["/usr/bin/systemctl", "disable", "--now", "cfi-aqm-metar-collect.timer"], check=False)
        subprocess.run(["/usr/bin/systemctl", "disable", "--now", "cfi-aqm-metar-trial-expire.timer"], check=False)
        raise
    return backup


def rollback(backup: Path) -> None:
    if os.geteuid() != 0:
        raise PermissionError("rollback must run as root")
    backup = Path(backup).resolve()
    if not (backup / "config.json").is_file() or not (backup / "trial.json").is_file():
        raise ValueError("a valid MET-003 backup directory is required")
    subprocess.run(["/usr/bin/python3", str(APP / "metar_trial_control.py"), "--stop",
                    "--config", str(CONFIG)], check=True)
    subprocess.run(["/usr/bin/systemctl", "disable", "--now", "cfi-aqm-metar-trial-expire.timer"], check=False)
    subprocess.run(["/usr/bin/systemctl", "stop", "cfi-aqm-metar-trial-expire.service"], check=False)
    for name in UNIT_NAMES:
        (UNIT_DIR / name).unlink(missing_ok=True)
    installed = ("run_metar_reference.py", "metar_trial_summary.py", "metar_trial_control.py",
                 "src/cfi_aqm_sources/__init__.py", "src/cfi_aqm_sources/adapter.py",
                 "src/cfi_aqm_sources/metar.py", "src/cfi_aqm_sources/purpleair.py",
                 "src/cfi_aqm_sources/reference_store.py")
    for relative in installed:
        source = backup / "app" / relative
        target = APP / relative
        if source.is_file():
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target)
        else:
            target.unlink(missing_ok=True)
    shutil.copy2(backup / "config.json", CONFIG)
    subprocess.run(["/usr/bin/systemctl", "daemon-reload"], check=True)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--payload-root", type=Path, required=True,
                        help="cfi-air-quality-monitor directory from the pinned Git checkout")
    parser.add_argument("--activate", action="store_true", help="owner-approved installation and activation")
    parser.add_argument("--rollback", type=Path, help="owner-executed rollback using the reported backup directory")
    args = parser.parse_args()
    if args.rollback:
        rollback(args.rollback)
        print(json.dumps({"status": "ROLLED_BACK", "backup": str(args.rollback)}, sort_keys=True))
        return 0
    if not args.activate:
        print("DRY RUN ONLY: verified payload and prepared paths; pass --activate only after owner approval")
        verify_manifest(args.payload_root)
        verify_payload_units(args.payload_root)
        print("payload checksums and systemd syntax: PASS; no files or services changed")
        return 0
    backup = install(args.payload_root.resolve(), Path("/var/backups/cfi-aqm-met-003"))
    print(json.dumps({"status": "TRIAL_ACTIVE", "backup": str(backup)}, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
