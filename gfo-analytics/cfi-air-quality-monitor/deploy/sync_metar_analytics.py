#!/usr/bin/env python3
"""Publish sanitized analytics from the separate METAR reference database."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

script_path = Path(__file__).resolve()
PROJECT_SRC = script_path.parent / "src"
if not PROJECT_SRC.is_dir():  # direct /opt/cfi-aqm-metar-reference installation layout
    PROJECT_SRC = script_path.parent.parent / "src"
sys.path.insert(0, str(PROJECT_SRC))

from cfi_aqm_sources.metar_analytics import publish_metar_analytics  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", type=Path, required=True, help="METAR reference.sqlite3")
    parser.add_argument("--target", type=Path, required=True, help="separate analytics SQLite path")
    args = parser.parse_args()
    try:
        result = publish_metar_analytics(args.source, args.target)
    except Exception as exc:
        print(json.dumps({"status": "FAIL", "error": type(exc).__name__}), file=sys.stderr)
        return 1
    print(json.dumps(result, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
