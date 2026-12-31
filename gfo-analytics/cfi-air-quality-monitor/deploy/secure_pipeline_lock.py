#!/usr/bin/env python3
"""Validate and open the shared analytics lock across systemd user namespaces.

Host-side initialization validates actual root ownership and writes a root-controlled
ownership attestation alongside the root-controlled lock directory. In a service user
namespace, unmapped host UID 0 is reported as overflowuid; the runtime accepts
that view only when the attestation binds the exact directory and lock inodes,
host owner/group, modes, and link counts. The attestation's trust comes from its
creation by the root initializer inside a directory the service group cannot
write, not from accepting an overflow UID as root.
"""
from __future__ import annotations

import argparse
import fcntl
import json
import os
import pwd
import stat
import sys
import tempfile
from pathlib import Path

LOCK = Path("/var/lib/cfi-aqm-analytics-lock/pipeline.lock")
SERVICE_USER = "cfi-aqm"
LOCK_MODE = 0o440
DIRECTORY_MODE = 0o750
ATTESTATION_NAME = ".pipeline-lock-ownership.json"
ATTESTATION_MODE = 0o440
ATTESTATION_VERSION = 1


def attestation_path(path: Path) -> Path:
    return path.parent.parent / f"{path.parent.name}{ATTESTATION_NAME}"


def _overflow_uid() -> int:
    try:
        return int(Path("/proc/sys/kernel/overflowuid").read_text().strip())
    except (OSError, ValueError):
        return 65534


def _namespace_gid(host_gid: int, gid_map_path: Path = Path("/proc/self/gid_map"),
                   overflow_path: Path = Path("/proc/sys/kernel/overflowgid")) -> int:
    """Translate a host GID into this process namespace, or return its overflow GID."""
    if type(host_gid) is not int or host_gid < 0:
        raise RuntimeError("attested host GID is invalid")
    try:
        rows = gid_map_path.read_text().splitlines()
        ranges = [tuple(map(int, line.split())) for line in rows if line.strip()]
        if any(len(row) != 3 or min(row) < 0 or row[2] < 1 for row in ranges):
            raise ValueError("invalid gid_map range")
        matches = [inside + (host_gid - outside)
                   for inside, outside, length in ranges
                   if outside <= host_gid < outside + length]
        if len(matches) > 1:
            raise ValueError("overlapping gid_map ranges")
        if matches:
            return matches[0]
        overflow_gid = int(overflow_path.read_text().strip())
        if overflow_gid < 0:
            raise ValueError("invalid overflow GID")
        return overflow_gid
    except (OSError, ValueError) as exc:
        raise RuntimeError("cannot determine namespace GID mapping") from exc


def _namespace_gid_matches(observed_gid: int, host_gid: int,
                           gid_map_path: Path = Path("/proc/self/gid_map"),
                           overflow_path: Path = Path("/proc/sys/kernel/overflowgid")) -> bool:
    return observed_gid == _namespace_gid(host_gid, gid_map_path, overflow_path)


def _stat_regular(path: Path, label: str) -> os.stat_result:
    st = path.lstat()
    if not stat.S_ISREG(st.st_mode) or stat.S_ISLNK(st.st_mode):
        raise RuntimeError(f"{label} is not a regular non-symlink file")
    return st


def _read_attestation(path: Path, service_gid: int) -> dict[str, int]:
    att_path = attestation_path(path)
    flags = os.O_RDONLY | getattr(os, "O_CLOEXEC", 0) | getattr(os, "O_NOFOLLOW", 0)
    fd = os.open(att_path, flags)
    try:
        opened = os.fstat(fd)
        current = att_path.lstat()
        att_dir = att_path.parent.lstat()
        if (not stat.S_ISREG(opened.st_mode) or opened.st_nlink != 1
                or opened.st_gid != service_gid
                or stat.S_IMODE(opened.st_mode) != ATTESTATION_MODE
                or opened.st_uid != att_dir.st_uid
                or not stat.S_ISDIR(att_dir.st_mode) or stat.S_ISLNK(att_dir.st_mode)
                or att_dir.st_mode & 0o022
                or (opened.st_dev, opened.st_ino) != (current.st_dev, current.st_ino)):
            raise RuntimeError("lock ownership attestation has unsafe type, group, mode, links, or identity")
        try:
            if opened.st_size > 8192:
                raise RuntimeError("lock ownership attestation is too large")
            chunks = []
            remaining = opened.st_size
            while remaining:
                chunk = os.read(fd, remaining)
                if not chunk:
                    raise RuntimeError("lock ownership attestation read was incomplete")
                chunks.append(chunk)
                remaining -= len(chunk)
            data = json.loads(b"".join(chunks).decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise RuntimeError("lock ownership attestation is invalid") from exc
        if not isinstance(data, dict) or data.get("version") != ATTESTATION_VERSION:
            raise RuntimeError("lock ownership attestation version is unsupported")
        numeric = ("host_uid", "host_gid", "directory_dev", "directory_ino", "directory_mode",
                   "directory_ctime_ns", "attestation_dir_uid", "attestation_dir_dev", "attestation_dir_ino", "attestation_dir_gid",
                   "attestation_dir_mode", "lock_dev", "lock_ino", "lock_gid", "lock_mode",
                   "lock_nlink", "lock_ctime_ns")
        if any(type(data.get(key)) is not int for key in numeric):
            raise RuntimeError("lock ownership attestation fields are invalid")
        if (not _matches_root_owner(att_dir.st_uid, data, data["host_uid"], att_dir.st_dev,
                                    att_dir.st_ino, "attestation_dir")
                or data["attestation_dir_uid"] != data["host_uid"]
                or (att_dir.st_dev, att_dir.st_ino, stat.S_IMODE(att_dir.st_mode)) !=
                (data["attestation_dir_dev"], data["attestation_dir_ino"], data["attestation_dir_mode"])
                or not _namespace_gid_matches(att_dir.st_gid, data["attestation_dir_gid"])):
            raise RuntimeError("lock ownership attestation directory identity changed")
        return data
    finally:
        os.close(fd)


def _matches_root_owner(observed_uid: int, attested: dict[str, int], root_uid: int,
                        device: int, inode: int, prefix: str) -> bool:
    if observed_uid == root_uid:
        return True
    # Overflow UID alone is never accepted as proof of host root ownership.
    if observed_uid != _overflow_uid():
        return False
    return (attested["host_uid"] == root_uid
            and attested[f"{prefix}_dev"] == device
            and attested[f"{prefix}_ino"] == inode)


def _validate_parent(path: Path, service_user: str = SERVICE_USER, root_uid: int = 0) -> tuple[int, int]:
    service = pwd.getpwnam(service_user)
    parent = path.parent
    st = parent.lstat()
    if (not stat.S_ISDIR(st.st_mode) or stat.S_ISLNK(st.st_mode)
            or st.st_gid != service.pw_gid or stat.S_IMODE(st.st_mode) != DIRECTORY_MODE):
        raise RuntimeError("pipeline lock parent has unsafe type, group, or permissions")
    if st.st_uid != root_uid:
        attestation = _read_attestation(path, service.pw_gid)
        if (not _matches_root_owner(st.st_uid, attestation, root_uid, st.st_dev, st.st_ino, "directory")
                or attestation["host_gid"] != service.pw_gid
                or attestation["directory_mode"] != DIRECTORY_MODE
                or attestation["directory_ctime_ns"] != st.st_ctime_ns):
            raise RuntimeError("pipeline lock parent is not host-root-owned as attested")
    return root_uid, service.pw_gid


def validate_fd(fd: int, path: Path = LOCK, service_user: str = SERVICE_USER, root_uid: int = 0) -> None:
    uid, gid = _validate_parent(path, service_user, root_uid)
    opened = os.fstat(fd)
    current = path.lstat()
    if stat.S_ISLNK(current.st_mode) or (opened.st_dev, opened.st_ino) != (current.st_dev, current.st_ino):
        raise RuntimeError("pipeline lock path changed during safe open")
    if (not stat.S_ISREG(opened.st_mode) or opened.st_nlink != 1
            or opened.st_gid != gid or stat.S_IMODE(opened.st_mode) != LOCK_MODE):
        raise RuntimeError("opened pipeline lock has unsafe type, group, links, or permissions")
    if opened.st_uid != uid:
        attestation = _read_attestation(path, gid)
        if (not _matches_root_owner(opened.st_uid, attestation, uid, opened.st_dev, opened.st_ino, "lock")
                or attestation["host_gid"] != gid or attestation["lock_gid"] != gid
                or attestation["lock_mode"] != LOCK_MODE or attestation["lock_nlink"] != 1):
            raise RuntimeError("opened pipeline lock is not host-root-owned as attested")
    # Even when the namespace maps root directly, require the root-installed
    # attestation and bind it to the opened object to detect inode replacement.
    att_path = attestation_path(path)
    if att_path.is_symlink() or not att_path.exists():
        raise RuntimeError("pipeline lock root ownership attestation is missing or unsafe")
    attestation = _read_attestation(path, gid)
    if (attestation["host_uid"] != uid or attestation["host_gid"] != gid
            or (attestation["directory_dev"], attestation["directory_ino"]) != (current.st_dev, path.parent.stat().st_ino)
            or attestation["directory_ctime_ns"] != path.parent.stat().st_ctime_ns
            or (attestation["lock_dev"], attestation["lock_ino"]) != (opened.st_dev, opened.st_ino)
            or attestation["lock_ctime_ns"] != opened.st_ctime_ns
            or attestation["directory_mode"] != DIRECTORY_MODE
            or attestation["lock_mode"] != LOCK_MODE or attestation["lock_nlink"] != 1):
        raise RuntimeError("pipeline lock identity does not match its root ownership attestation")


def open_lock(path: Path = LOCK, service_user: str = SERVICE_USER, root_uid: int = 0) -> int:
    _validate_parent(path, service_user, root_uid)
    flags = os.O_RDONLY | getattr(os, "O_CLOEXEC", 0) | getattr(os, "O_NOFOLLOW", 0)
    fd = os.open(path, flags)
    try:
        validate_fd(fd, path, service_user, root_uid)
        fcntl.flock(fd, fcntl.LOCK_EX)
        return fd
    except Exception:
        os.close(fd)
        raise


def check_lock(path: Path = LOCK, service_user: str = SERVICE_USER, root_uid: int = 0) -> None:
    """Validate identity without acquiring the inter-process lock or writing."""
    _validate_parent(path, service_user, root_uid)
    fd = os.open(path, os.O_RDONLY | getattr(os, "O_CLOEXEC", 0) | getattr(os, "O_NOFOLLOW", 0))
    try:
        validate_fd(fd, path, service_user, root_uid)
    finally:
        os.close(fd)


def _attestation_payload(path: Path, root_uid: int, gid: int) -> dict[str, int]:
    directory = path.parent.lstat()
    att_dir = attestation_path(path).parent.lstat()
    lock = _stat_regular(path, "pipeline lock")
    if (directory.st_uid != root_uid or directory.st_gid != gid
            or stat.S_IMODE(directory.st_mode) != DIRECTORY_MODE):
        raise RuntimeError("host initializer refuses a lock directory not owned by root and service group")
    if (not stat.S_ISDIR(att_dir.st_mode) or stat.S_ISLNK(att_dir.st_mode)
            or att_dir.st_uid != root_uid or att_dir.st_mode & 0o022):
        raise RuntimeError("host initializer refuses an unsafe attestation parent directory")
    if (lock.st_uid != root_uid or lock.st_gid != gid or stat.S_IMODE(lock.st_mode) != LOCK_MODE
            or lock.st_nlink != 1):
        raise RuntimeError("host initializer refuses a lock not owned by root and service group")
    return {"version": ATTESTATION_VERSION, "host_uid": root_uid, "host_gid": gid,
            "directory_dev": directory.st_dev, "directory_ino": directory.st_ino,
            "directory_mode": DIRECTORY_MODE, "directory_ctime_ns": directory.st_ctime_ns,
            "attestation_dir_uid": root_uid, "attestation_dir_dev": att_dir.st_dev, "attestation_dir_ino": att_dir.st_ino,
            "attestation_dir_gid": att_dir.st_gid, "attestation_dir_mode": stat.S_IMODE(att_dir.st_mode),
            "lock_dev": lock.st_dev, "lock_ino": lock.st_ino, "lock_gid": gid,
            "lock_mode": LOCK_MODE, "lock_nlink": 1, "lock_ctime_ns": lock.st_ctime_ns}


def _write_attestation(path: Path, payload: dict[str, int], root_uid: int, gid: int) -> None:
    destination = attestation_path(path)
    if destination.is_symlink():
        raise RuntimeError("lock ownership attestation path is a symlink")
    if destination.exists():
        old = _stat_regular(destination, "lock ownership attestation")
        if (old.st_uid != root_uid or old.st_gid != gid or old.st_nlink != 1
                or stat.S_IMODE(old.st_mode) != ATTESTATION_MODE):
            raise RuntimeError("existing lock ownership attestation has unsafe host metadata")
        if destination.read_text(encoding="utf-8") == json.dumps(payload, sort_keys=True, separators=(",", ":")) + "\n":
            return
    fd, temp_name = tempfile.mkstemp(prefix=".pipeline-lock-attestation.", dir=destination.parent)
    temp = Path(temp_name)
    try:
        os.fchown(fd, root_uid, gid)
        os.fchmod(fd, ATTESTATION_MODE)
        body = (json.dumps(payload, sort_keys=True, separators=(",", ":")) + "\n").encode()
        view = memoryview(body)
        while view:
            view = view[os.write(fd, view):]
        os.fsync(fd)
        os.close(fd); fd = -1
        os.replace(temp, destination)
        dirfd = os.open(destination.parent, os.O_RDONLY | os.O_DIRECTORY)
        try: os.fsync(dirfd)
        finally: os.close(dirfd)
    finally:
        if fd >= 0: os.close(fd)
        temp.unlink(missing_ok=True)


def initialize(path: Path = LOCK, service_user: str = SERVICE_USER, root_uid: int = 0) -> None:
    if root_uid == 0 and os.geteuid() != 0:
        raise RuntimeError("lock ownership attestation requires the host root UID namespace")
    uid, gid = _validate_parent(path, service_user, root_uid)
    created = False
    try:
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_RDWR | os.O_NOFOLLOW, LOCK_MODE)
        created = True
    except FileExistsError:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | getattr(os, "O_CLOEXEC", 0))
    try:
        if created:
            os.fchown(fd, uid, gid)
            os.fchmod(fd, LOCK_MODE)
        # Host-side init must see real host-root ownership; it must never mint
        # an attestation from a namespace's overflow-UID view.
        opened = os.fstat(fd)
        parent = path.parent.lstat()
        if opened.st_uid != uid or parent.st_uid != uid:
            raise RuntimeError("lock attestation may only be initialized from the host UID namespace")
        if (opened.st_gid != gid or stat.S_IMODE(opened.st_mode) != LOCK_MODE
                or opened.st_nlink != 1 or not stat.S_ISREG(opened.st_mode)):
            raise RuntimeError("lock object is unsafe before attestation")
        os.fsync(fd)
    finally:
        os.close(fd)
    payload = _attestation_payload(path, uid, gid)
    _write_attestation(path, payload, uid, gid)


def execute(command: list[str], path: Path = LOCK, service_user: str = SERVICE_USER) -> None:
    if not command:
        raise ValueError("a command is required after --")
    fd = open_lock(path, service_user)
    os.set_inheritable(fd, True)
    os.environ["CFI_AQM_PIPELINE_LOCK_FD"] = str(fd)
    os.execvp(command[0], command)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--lock", type=Path, default=LOCK)
    parser.add_argument("--service-user", default=SERVICE_USER)
    parser.add_argument("action", choices=("init", "check", "run"))
    parser.add_argument("command", nargs=argparse.REMAINDER)
    args = parser.parse_args(argv)
    if args.action == "init":
        if args.command:
            parser.error("init does not accept a command")
        initialize(args.lock, args.service_user)
        return 0
    if args.action == "check":
        if args.command:
            parser.error("check does not accept a command")
        check_lock(args.lock, args.service_user)
        print("pipeline lock identity and access checks passed")
        return 0
    command = args.command[1:] if args.command[:1] == ["--"] else args.command
    execute(command, args.lock, args.service_user)
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, RuntimeError, ValueError) as exc:
        print(f"secure pipeline lock: {exc}", file=sys.stderr)
        raise SystemExit(1)
