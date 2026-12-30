#!/usr/bin/env python3
"""Serialize the analytics pipeline and run snapshot then transform in order."""
from __future__ import annotations

import fcntl
import subprocess
from pathlib import Path

LOCK = Path('/var/lib/cfi-aqm-analytics/pipeline.lock')
SYSTEMCTL = '/usr/bin/systemctl'
UNITS = ('cfi-aqm-snapshot.service', 'cfi-aqm-analytics-sync.service')


def run(lock_path: Path = LOCK, command_runner=subprocess.run) -> None:
    with lock_path.open('a+') as lock:
        fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
        for unit in UNITS:
            command_runner([SYSTEMCTL, '--user', 'start', unit], check=True)


if __name__ == '__main__':
    run()
