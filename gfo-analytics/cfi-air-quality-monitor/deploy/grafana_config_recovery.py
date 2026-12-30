#!/usr/bin/env python3
"""Integrity-checked, metadata-preserving recovery for root-managed Grafana files."""
from __future__ import annotations

import argparse
import base64
import ctypes
import hashlib
import json
import os
import shutil
import stat
import sys
import tempfile
import uuid
from pathlib import Path

AT_FDCWD = -100
RENAME_EXCHANGE = 2


def _canonical(value) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":")).encode()


def _xattrs(path: Path, *, follow_symlinks: bool) -> dict[str, str]:
    if not hasattr(os, "listxattr"):
        return {}
    result = {}
    for name in sorted(os.listxattr(path, follow_symlinks=follow_symlinks)):
        value = os.getxattr(path, name, follow_symlinks=follow_symlinks)
        result[name] = base64.b64encode(value).decode("ascii")
    return result


def _entry(path: Path, relative: str, *, follow_symlinks: bool = False) -> dict:
    st = path.stat() if follow_symlinks else path.lstat()
    mode = stat.S_IMODE(st.st_mode)
    item = {"path": relative, "mode": mode, "uid": st.st_uid, "gid": st.st_gid,
            "xattrs": _xattrs(path, follow_symlinks=follow_symlinks)}
    if stat.S_ISDIR(st.st_mode):
        item["type"] = "directory"
    elif stat.S_ISREG(st.st_mode):
        item["type"] = "file"
        digest = hashlib.sha256()
        with path.open("rb") as stream:
            for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(chunk)
        item["size"] = st.st_size
        item["sha256"] = digest.hexdigest()
    else:
        raise RuntimeError(f"unsupported recovery object type at {path}")
    return item


def _tree_manifest(root: Path) -> list[dict]:
    if root.is_symlink():
        raise RuntimeError(f"refusing symlink recovery path: {root}")
    items = [_entry(root, ".")]
    if root.is_dir():
        for current, dirs, files in os.walk(root, topdown=True, followlinks=False):
            dirs.sort(); files.sort()
            current_path = Path(current)
            for name in dirs + files:
                child = current_path / name
                if child.is_symlink():
                    raise RuntimeError(f"refusing symlink in recovery tree: {child}")
                items.append(_entry(child, child.relative_to(root).as_posix()))
    return items


def _copy_xattrs(source: Path, destination: Path) -> None:
    if not hasattr(os, "listxattr"):
        return
    for name in os.listxattr(source, follow_symlinks=False):
        os.setxattr(destination, name, os.getxattr(source, name, follow_symlinks=False), follow_symlinks=False)


def _copy_node(source: Path, destination: Path) -> None:
    st = source.lstat()
    if stat.S_ISDIR(st.st_mode):
        destination.mkdir(mode=0o700)
        for name in sorted(os.listdir(source)):
            _copy_node(source / name, destination / name)
        os.chown(destination, st.st_uid, st.st_gid)
        os.chmod(destination, stat.S_IMODE(st.st_mode))
        _copy_xattrs(source, destination)
        os.utime(destination, ns=(st.st_atime_ns, st.st_mtime_ns), follow_symlinks=False)
    elif stat.S_ISREG(st.st_mode):
        with source.open("rb") as src, destination.open("xb") as dst:
            shutil.copyfileobj(src, dst, length=1024 * 1024)
            dst.flush(); os.fsync(dst.fileno())
        os.chown(destination, st.st_uid, st.st_gid)
        os.chmod(destination, stat.S_IMODE(st.st_mode))
        _copy_xattrs(source, destination)
        os.utime(destination, ns=(st.st_atime_ns, st.st_mtime_ns), follow_symlinks=False)
    else:
        raise RuntimeError(f"unsupported recovery object type at {source}")


def _fsync_tree(root: Path) -> None:
    if root.is_dir():
        for current, dirs, files in os.walk(root):
            for name in files:
                path = Path(current) / name
                fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
                try: os.fsync(fd)
                finally: os.close(fd)
        for current, dirs, files in os.walk(root, topdown=False):
            fd = os.open(current, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
            try: os.fsync(fd)
            finally: os.close(fd)
    else:
        fd = os.open(root, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
        try: os.fsync(fd)
        finally: os.close(fd)


def _snapshot_path(state_dir: Path, key: str) -> Path:
    if not key or any(ch not in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_." for ch in key):
        raise ValueError("invalid recovery key")
    return state_dir / f"{key}.snapshot"


def backup(source, state_dir, key):
    source = Path(source)
    state_dir = Path(state_dir)
    state_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    if state_dir.is_symlink() or state_dir.stat().st_uid != os.geteuid() or (state_dir.stat().st_mode & 0o022):
        raise RuntimeError("recovery directory must be owned by the invoking administrator and not group/world writable")
    if source.is_symlink():
        raise RuntimeError(f"refusing symlink backup source: {source}")
    destination = _snapshot_path(state_dir, key)
    if destination.exists() or destination.is_symlink():
        raise RuntimeError(f"recovery snapshot already exists; refusing reuse: {destination}")
    temp = state_dir / f".{key}.{uuid.uuid4().hex}.tmp"
    temp.mkdir(mode=0o700)
    try:
        present = source.exists()
        if present:
            obj = temp / "object"
            _copy_node(source, obj)
            entries = _tree_manifest(obj)
        else:
            entries = []
        manifest = {"version": 1, "key": key, "present": present, "entries": entries}
        raw = _canonical(manifest)
        (temp / "manifest.json").write_bytes(raw)
        (temp / "manifest.sha256").write_text(hashlib.sha256(raw).hexdigest() + "\n", encoding="ascii")
        os.chmod(temp / "manifest.json", 0o600); os.chmod(temp / "manifest.sha256", 0o600)
        _fsync_tree(temp)
        os.replace(temp, destination)
        fd = os.open(state_dir, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
        try: os.fsync(fd)
        finally: os.close(fd)
    finally:
        if temp.exists(): shutil.rmtree(temp)
    return destination


def _load_snapshot(state_dir: Path, key: str) -> tuple[Path, dict]:
    snap = _snapshot_path(state_dir, key)
    if snap.is_symlink() or not snap.is_dir():
        raise RuntimeError(f"recovery snapshot is missing or unsafe: {snap}")
    if snap.stat().st_uid != os.geteuid() or snap.stat().st_mode & 0o077:
        raise RuntimeError("recovery snapshot must be administrator-owned and mode 0700")
    for name in ("manifest.json", "manifest.sha256"):
        item = snap / name
        st = item.lstat()
        if not stat.S_ISREG(st.st_mode) or st.st_uid != os.geteuid() or stat.S_IMODE(st.st_mode) != 0o600:
            raise RuntimeError(f"unsafe recovery metadata file: {item}")
    raw = (snap / "manifest.json").read_bytes()
    expected = (snap / "manifest.sha256").read_text(encoding="ascii").strip()
    if hashlib.sha256(raw).hexdigest() != expected:
        raise RuntimeError("recovery manifest digest mismatch")
    manifest = json.loads(raw)
    if manifest.get("version") != 1 or manifest.get("key") != key:
        raise RuntimeError("recovery manifest identity mismatch")
    if manifest.get("present"):
        actual = _tree_manifest(snap / "object")
        if actual != manifest.get("entries"):
            raise RuntimeError("recovery snapshot content or metadata digest mismatch")
    elif manifest.get("entries"):
        raise RuntimeError("absent-path recovery manifest unexpectedly contains objects")
    return snap, manifest


def _rename_exchange(left: Path, right: Path) -> None:
    libc = ctypes.CDLL(None, use_errno=True)
    fn = getattr(libc, "renameat2", None)
    if fn is None:
        raise RuntimeError("atomic directory exchange is unavailable on this host")
    fn.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint]
    fn.restype = ctypes.c_int
    if fn(AT_FDCWD, os.fsencode(left), AT_FDCWD, os.fsencode(right), RENAME_EXCHANGE) != 0:
        err = ctypes.get_errno()
        raise OSError(err, os.strerror(err))


def restore(destination, state_dir, key):
    destination = Path(destination)
    state_dir = Path(state_dir)
    snap, manifest = _load_snapshot(state_dir, key)
    destination.parent.mkdir(parents=True, exist_ok=True)
    stage = destination.parent / f".{destination.name}.restore-{uuid.uuid4().hex}"
    if manifest["present"]:
        _copy_node(snap / "object", stage)
        if _tree_manifest(stage) != manifest["entries"]:
            if stage.is_dir(): shutil.rmtree(stage)
            else: stage.unlink(missing_ok=True)
            raise RuntimeError("staged restore failed integrity/metadata validation")
        _fsync_tree(stage)
    try:
        if not manifest["present"]:
            if destination.exists() or destination.is_symlink():
                quarantine = destination.parent / f".{destination.name}.removed-{uuid.uuid4().hex}"
                os.replace(destination, quarantine)
                try:
                    if quarantine.is_dir() and not quarantine.is_symlink(): shutil.rmtree(quarantine)
                    else: quarantine.unlink()
                except Exception:
                    if not (destination.exists() or destination.is_symlink()):
                        os.replace(quarantine, destination)
                    raise
        elif not (destination.exists() or destination.is_symlink()):
            os.replace(stage, destination)
        elif destination.is_dir() and stage.is_dir() and not destination.is_symlink():
            _rename_exchange(stage, destination)
            try:
                if _tree_manifest(destination) != manifest["entries"]:
                    raise RuntimeError("restored destination failed post-switch verification")
            except Exception:
                _rename_exchange(stage, destination)
                raise
            shutil.rmtree(stage)
        else:
            os.replace(stage, destination)
        fd = os.open(destination.parent, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
        try: os.fsync(fd)
        finally: os.close(fd)
    finally:
        if stage.exists() and stage.is_dir() and not stage.is_symlink(): shutil.rmtree(stage)
        elif stage.exists() or stage.is_symlink(): stage.unlink(missing_ok=True)


def atomic_publish(source, destination):
    source = Path(source)
    destination = Path(destination)
    if source.is_symlink() or not source.exists():
        raise RuntimeError("publish source must be an existing non-symlink path")
    _tree_manifest(source)
    if source.parent.resolve() != destination.parent.resolve():
        raise RuntimeError("atomic publish source and destination must share a parent directory")
    if not (destination.exists() or destination.is_symlink()):
        os.replace(source, destination)
    elif source.is_dir() and destination.is_dir() and not destination.is_symlink():
        _rename_exchange(source, destination)
        shutil.rmtree(source)
    else:
        os.replace(source, destination)
    fd = os.open(destination.parent, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
    try: os.fsync(fd)
    finally: os.close(fd)


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=("backup", "restore", "verify", "publish"))
    parser.add_argument("path")
    parser.add_argument("state_dir")
    parser.add_argument("key")
    args = parser.parse_args(argv)
    try:
        if args.action == "backup":
            print(backup(args.path, args.state_dir, args.key))
        elif args.action == "restore":
            restore(args.path, args.state_dir, args.key)
        elif args.action == "verify":
            _, manifest = _load_snapshot(Path(args.path), args.key)
            print(json.dumps({"key": args.key, "present": manifest["present"], "entries": len(manifest["entries"])}, sort_keys=True))
        elif args.action == "publish":
            atomic_publish(args.path, args.state_dir)
    except (OSError, RuntimeError, ValueError) as exc:
        print(f"Grafana recovery error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
