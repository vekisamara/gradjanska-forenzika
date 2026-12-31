#!/usr/bin/env python3
"""One-shot LQBK METAR acceptance runner; live access requires explicit config."""
from __future__ import annotations

import argparse
import datetime as dt
import json
import math
import sys
from pathlib import Path

_SCRIPT_DIR = Path(__file__).resolve().parent
_PROJECT_SRC_CANDIDATES = (_SCRIPT_DIR / "src", _SCRIPT_DIR.parent / "src")
PROJECT_SRC = next((path for path in _PROJECT_SRC_CANDIDATES if path.is_dir()), None)
if PROJECT_SRC is None:
    raise RuntimeError("cannot locate cfi_aqm_sources/src beside deployed runner or project deploy directory")
if str(PROJECT_SRC) not in sys.path:
    sys.path.insert(0, str(PROJECT_SRC))

from cfi_aqm_sources.adapter import AcquisitionPlan, SourceError
from cfi_aqm_sources.metar import DEFAULT_FIELDS, MetarAdapter, MetarRequestGate
from cfi_aqm_sources.reference_store import ReferenceStore


def load_config(path: Path) -> dict[str, object]:
    raw = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError("configuration must be a JSON object")
    if raw.get("station_id") != "LQBK":
        raise ValueError("acceptance runner is restricted to station LQBK")
    interval = int(raw.get("interval_seconds", 900))
    daily = int(raw.get("max_calls_per_utc_day", 96))
    hours = raw.get("history_hours", 2)
    if isinstance(hours, bool) or not isinstance(hours, (int, float)) or not math.isfinite(float(hours)) or not float(hours).is_integer():
        raise ValueError("history_hours must be whole hours; fractional values are unsupported by the API")
    hours = int(hours)
    if interval < 900 or daily > 96 or daily < 1 or not 1 <= hours <= 2:
        raise ValueError("trial limits must be >=15-minute interval, <=96 calls/day and 1-2 history hours")
    if not isinstance(raw.get("live_enabled"), bool):
        raise ValueError("live_enabled must be an explicit boolean")
    root = Path(str(raw.get("root", "/var/lib/cfi-aqm-meteo")))
    if not root.is_absolute():
        raise ValueError("reference root must be an absolute path")
    expiry_raw = raw.get("trial_expires_at_utc")
    expiry = None
    if expiry_raw is not None:
        if not isinstance(expiry_raw, str):
            raise ValueError("trial_expires_at_utc must be an ISO-8601 UTC timestamp")
        try:
            expiry = dt.datetime.fromisoformat(expiry_raw.replace("Z", "+00:00"))
        except ValueError as exc:
            raise ValueError("trial_expires_at_utc must be an ISO-8601 UTC timestamp") from exc
        if expiry.tzinfo is None or expiry.utcoffset() != dt.timedelta(0):
            raise ValueError("trial_expires_at_utc must include UTC offset Z or +00:00")
    return {"live_enabled": raw["live_enabled"], "station_id": "LQBK", "interval_seconds": interval,
            "max_calls_per_utc_day": daily, "history_hours": hours, "root": root,
            "trial_expires_at_utc": expiry}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--verify", action="store_true", help="strictly read-only verification; never initialize or contact the API")
    parser.add_argument("--bounded-trial", action="store_true", help="require an unexpired UTC trial deadline")
    args = parser.parse_args(argv)
    try:
        config = load_config(args.config)
        if args.verify:
            verification = ReferenceStore.verify_readonly(config["root"])
            print(json.dumps(verification, sort_keys=True))
            return 0 if verification["status"] == "PASS" else 2
        expiry = config["trial_expires_at_utc"]
        if args.bounded_trial and (expiry is None or dt.datetime.now(dt.timezone.utc) >= expiry):
            raise SourceError("bounded METAR trial is missing a future deadline or has expired")
        store = ReferenceStore(config["root"])
        if not config["live_enabled"]:
            raise SourceError("live acquisition is disabled in configuration")
        gate = MetarRequestGate(store.root / "request-gate.sqlite3",
                                interval_seconds=config["interval_seconds"],
                                max_calls_per_day=config["max_calls_per_utc_day"])
        adapter = MetarAdapter(gate, live_authorized=config["live_enabled"], hours=config["history_hours"])
        plan = AcquisitionPlan(adapter.source_id, config["interval_seconds"], config["max_calls_per_utc_day"],
                               400, 400, ("LQBK",), DEFAULT_FIELDS)
        recovered = store.recover_pending(adapter, plan)
        if args.bounded_trial and dt.datetime.now(dt.timezone.utc) >= expiry:
            raise SourceError("bounded METAR trial expired before request start")
        response = adapter.fetch(plan)
        observations = ()
        parse_failure = None
        if response.http_status == 200:
            try:
                observations = adapter.parse(response)
            except SourceError as exc:
                parse_failure = exc
        store.record(response, plan, observations,
                     validation_status="parse_error" if parse_failure else None)
        report = {"acquisition_id": response.acquisition_id, "http_status": response.http_status,
                  "observation_count": len(observations), "completed_at_utc": response.completed_at_utc,
                  "recovered_pending_acquisitions": recovered}
        print(json.dumps(report, sort_keys=True))
        if parse_failure:
            raise parse_failure
        if response.http_status != 200:
            return 3
        verification = store.verify_and_record_audit()
        print(json.dumps(verification, sort_keys=True))
        return 0 if verification["status"] == "PASS" else 4
    except (OSError, ValueError, json.JSONDecodeError, SourceError) as exc:
        print(f"metar-reference: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
