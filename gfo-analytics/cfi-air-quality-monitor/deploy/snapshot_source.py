#!/usr/bin/env python3
"""Create a standalone SQLite snapshot of the collector DB with SQLite Backup API."""
from __future__ import annotations

import argparse
import os
import sqlite3
import tempfile
from pathlib import Path


def snapshot(source: Path, target: Path, progress=None) -> dict:
    source = source.resolve(strict=True)
    target = target.absolute()
    if target.exists() and target.resolve() == source:
        raise ValueError("staging target must be separate from collector source")
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix=f".{target.name}.", suffix=".staging", dir=target.parent)
    os.close(fd)
    stage = Path(name)
    try:
        # SQLite needs its shared-memory coordination path for WAL databases.
        # The service sandbox grants this producer only the collector's existing
        # data directory plus its private staging directory. The source is mode=ro.
        src = sqlite3.connect(f"file:{source}?mode=ro", uri=True, timeout=30)
        try:
            dst = sqlite3.connect(stage, timeout=30)
            try:
                src.backup(dst, pages=256, sleep=0.05, progress=progress)
                mode = dst.execute("PRAGMA journal_mode=DELETE").fetchone()[0]
                if str(mode).lower() != "delete":
                    raise RuntimeError(f"could not normalize staging journal mode: {mode}")
                integrity = dst.execute("PRAGMA integrity_check").fetchone()[0]
                if integrity != "ok":
                    raise RuntimeError(f"staging integrity_check failed: {integrity}")
                tables = dst.execute("SELECT count(*) FROM sqlite_master WHERE type='table'").fetchone()[0]
            finally:
                dst.close()
        finally:
            src.close()

        # A standalone, DELETE-journal staging DB must not depend on sidecars.
        if Path(str(stage) + "-wal").exists() or Path(str(stage) + "-shm").exists():
            raise RuntimeError("staging SQLite sidecars remain after close")
        os.chmod(stage, 0o600)
        with stage.open("rb") as stream:
            os.fsync(stream.fileno())
        os.replace(stage, target)
        dir_fd = os.open(target.parent, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
        try:
            os.fsync(dir_fd)
        finally:
            os.close(dir_fd)
        return {"ok": True, "integrity": integrity, "journal_mode": str(mode).lower(), "table_count": tables}
    finally:
        for candidate in (stage, Path(str(stage) + "-wal"), Path(str(stage) + "-shm")):
            try:
                candidate.unlink()
            except FileNotFoundError:
                pass


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--target", type=Path, required=True)
    args = parser.parse_args(argv)
    import json
    print(json.dumps(snapshot(args.source, args.target), sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
