#!/usr/bin/env python3
"""Root-only local backup/restore primitives for FIX03 Grafana configuration."""

import argparse
import os
import shutil
import sys
import uuid
from pathlib import Path


def backup(source, state_dir, key):
    source = Path(source)
    state_dir = Path(state_dir)
    state_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    saved = state_dir / f"{key}.before"
    temp = state_dir / f".{key}.{uuid.uuid4().hex}.tmp"
    for marker in (state_dir / f"{key}.present", state_dir / f"{key}.absent"):
        marker.unlink(missing_ok=True)
    if saved.is_dir() and not saved.is_symlink():
        shutil.rmtree(saved)
    else:
        saved.unlink(missing_ok=True)
    if source.exists() or source.is_symlink():
        if source.is_dir() and not source.is_symlink():
            shutil.copytree(source, temp, symlinks=True, copy_function=shutil.copy2)
        else:
            shutil.copy2(source, temp, follow_symlinks=False)
        os.replace(temp, saved)
        marker = state_dir / f"{key}.present"
    else:
        marker = state_dir / f"{key}.absent"
    marker.write_text("FIX03 Grafana configuration recovery marker\n")
    os.chmod(marker, 0o600)


def restore(destination, state_dir, key):
    destination = Path(destination)
    state_dir = Path(state_dir)
    present = state_dir / f"{key}.present"
    absent = state_dir / f"{key}.absent"
    saved = state_dir / f"{key}.before"
    if present.exists() == absent.exists():
        raise RuntimeError(f"expected exactly one recovery marker for {key}")
    if present.exists() and not (saved.exists() or saved.is_symlink()):
        raise RuntimeError(f"recovery data is missing for {key}")
    if destination.is_dir() and not destination.is_symlink():
        shutil.rmtree(destination)
    else:
        destination.unlink(missing_ok=True)
    if present.exists():
        destination.parent.mkdir(parents=True, exist_ok=True)
        if saved.is_dir() and not saved.is_symlink():
            shutil.copytree(saved, destination, symlinks=True, copy_function=shutil.copy2)
        else:
            shutil.copy2(saved, destination, follow_symlinks=False)


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=("backup", "restore"))
    parser.add_argument("path")
    parser.add_argument("state_dir")
    parser.add_argument("key")
    args = parser.parse_args(argv)
    try:
        if args.action == "backup":
            backup(args.path, args.state_dir, args.key)
        else:
            restore(args.path, args.state_dir, args.key)
    except (OSError, RuntimeError) as exc:
        print(f"Grafana configuration recovery error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
