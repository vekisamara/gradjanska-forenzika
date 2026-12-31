#!/usr/bin/env python3
"""Serialize the analytics pipeline and run snapshot then transform in order."""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from secure_pipeline_lock import LOCK, open_lock
SYSTEMCTL = '/usr/bin/systemctl'
UNITS = ('cfi-aqm-snapshot.service', 'cfi-aqm-analytics-sync.service')


def run(lock_path: Path = LOCK, command_runner=subprocess.run) -> None:
    fd = open_lock(lock_path)
    try:
        for unit in UNITS:
            command_runner([SYSTEMCTL, '--user', 'start', unit], check=True)
    finally:
        import os
        os.close(fd)


if __name__ == '__main__':
    run()
