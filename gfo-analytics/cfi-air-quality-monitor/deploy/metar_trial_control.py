#!/usr/bin/env python3
"""Root-only stop/expiry helper for the bounded METAR trial."""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import subprocess
import tempfile
from pathlib import Path


def disable_trial(config_path: Path, *, require_expired: bool) -> None:
    if os.geteuid() != 0:
        raise PermissionError("trial stop helper requires root")
    config_path = Path(config_path)
    if config_path.is_symlink() or not config_path.is_file():
        raise ValueError("trial config must be an existing regular non-symlink file")
    config = json.loads(config_path.read_text(encoding="utf-8"))
    if require_expired:
        expiry_raw = config.get("trial_expires_at_utc")
        if not isinstance(expiry_raw, str):
            raise ValueError("trial deadline is missing")
        expiry = dt.datetime.fromisoformat(expiry_raw.replace("Z", "+00:00"))
        if expiry.tzinfo is None or expiry.utcoffset() != dt.timedelta(0):
            raise ValueError("trial deadline must be UTC")
        if dt.datetime.now(dt.timezone.utc) < expiry:
            raise ValueError("refusing automatic expiry before the configured UTC deadline")
    config["live_enabled"] = False
    data = (json.dumps(config, indent=2, sort_keys=True) + "\n").encode("utf-8")
    fd, name = tempfile.mkstemp(prefix=".config-expire-", dir=config_path.parent)
    try:
        os.fchmod(fd, config_path.stat().st_mode & 0o777)
        os.fchown(fd, 0, config_path.stat().st_gid)
        with os.fdopen(fd, "wb", closefd=True) as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(name, config_path)
        dirfd = os.open(config_path.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(dirfd)
        finally:
            os.close(dirfd)
    finally:
        try:
            os.unlink(name)
        except FileNotFoundError:
            pass
    subprocess.run(["/usr/bin/systemctl", "disable", "--now", "cfi-aqm-metar-collect.timer"], check=True)
    subprocess.run(["/usr/bin/systemctl", "stop", "cfi-aqm-metar-collect.service"], check=False)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_mutually_exclusive_group(required=True)
    actions.add_argument("--expire", action="store_true")
    actions.add_argument("--stop", action="store_true")
    parser.add_argument("--config", type=Path, default=Path("/etc/cfi-aqm-meteo/config.json"))
    args = parser.parse_args()
    disable_trial(args.config, require_expired=args.expire)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
