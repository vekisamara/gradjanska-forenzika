#!/usr/bin/env python3
"""Open the shared analytics lock through a root-controlled directory safely."""
from __future__ import annotations

import argparse
import fcntl
import grp
import os
import pwd
import stat
import sys
from pathlib import Path

LOCK = Path("/var/lib/cfi-aqm-analytics-lock/pipeline.lock")
SERVICE_USER = "cfi-aqm"
LOCK_MODE = 0o440
DIRECTORY_MODE = 0o750


def _validate_parent(path: Path, service_user: str = SERVICE_USER, root_uid: int = 0) -> tuple[int, int]:
    service = pwd.getpwnam(service_user)
    parent = path.parent
    st = parent.lstat()
    if (not stat.S_ISDIR(st.st_mode) or stat.S_ISLNK(st.st_mode)
            or st.st_uid != root_uid or st.st_gid != service.pw_gid
            or stat.S_IMODE(st.st_mode) != DIRECTORY_MODE):
        raise RuntimeError("pipeline lock parent is not the expected root-controlled directory")
    return root_uid, service.pw_gid


def validate_fd(fd: int, path: Path = LOCK, service_user: str = SERVICE_USER, root_uid: int = 0) -> None:
    uid, gid = _validate_parent(path, service_user, root_uid)
    opened = os.fstat(fd)
    current = path.lstat()
    if stat.S_ISLNK(current.st_mode) or (opened.st_dev, opened.st_ino) != (current.st_dev, current.st_ino):
        raise RuntimeError("pipeline lock path changed during safe open")
    if (not stat.S_ISREG(opened.st_mode) or opened.st_nlink != 1
            or opened.st_uid != uid or opened.st_gid != gid
            or stat.S_IMODE(opened.st_mode) != LOCK_MODE):
        raise RuntimeError("opened pipeline lock has unsafe type, ownership, links, or permissions")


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


def initialize(path: Path = LOCK) -> None:
    uid, gid = _validate_parent(path)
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
        validate_fd(fd, path)
        os.fsync(fd)
    finally:
        os.close(fd)


def execute(command: list[str], path: Path = LOCK) -> None:
    if not command:
        raise ValueError("a command is required after --")
    fd = open_lock(path)
    os.set_inheritable(fd, True)
    os.environ["CFI_AQM_PIPELINE_LOCK_FD"] = str(fd)
    os.execvp(command[0], command)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--lock", type=Path, default=LOCK)
    parser.add_argument("action", choices=("init", "run"))
    parser.add_argument("command", nargs=argparse.REMAINDER)
    args = parser.parse_args(argv)
    if args.action == "init":
        if args.command:
            parser.error("init does not accept a command")
        initialize(args.lock)
        return 0
    command = args.command[1:] if args.command[:1] == ["--"] else args.command
    execute(command, args.lock)
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, RuntimeError, ValueError) as exc:
        print(f"secure pipeline lock: {exc}", file=sys.stderr)
        raise SystemExit(1)
