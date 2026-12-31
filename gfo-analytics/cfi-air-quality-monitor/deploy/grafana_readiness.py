#!/usr/bin/env python3
"""Bounded Grafana listener and HTTP readiness checks for admin scripts."""
from __future__ import annotations

import argparse
import ipaddress
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request


PROCESS_RE = re.compile(r'users:\(\("(?:grafana|grafana-server)(?:"|,)')


def endpoint(value: str) -> tuple[str, int]:
    value = value.strip()
    if value.startswith("["):
        close = value.find("]")
        if close < 0 or close + 1 >= len(value) or value[close + 1] != ":":
            raise ValueError(f"invalid listening endpoint: {value}")
        address, port_text = value[1:close], value[close + 2 :]
    else:
        address, sep, port_text = value.rpartition(":")
        if not sep:
            raise ValueError(f"invalid listening endpoint: {value}")
    if address in ("*", "0.0.0.0", "::"):
        raise ValueError("wildcard Grafana endpoints are not accepted")
    try:
        normalized = ipaddress.ip_address(address).compressed
        port = int(port_text)
    except (ValueError, TypeError) as exc:
        raise ValueError(f"invalid listening endpoint: {value}") from exc
    if not 1 <= port <= 65535:
        raise ValueError(f"invalid listening port: {port}")
    return normalized, port


def render_endpoint(item: tuple[str, int]) -> str:
    address, port = item
    return f"[{address}]:{port}" if ":" in address else f"{address}:{port}"


def grafana_endpoints(ss_output: str) -> set[tuple[str, int]]:
    """Extract only Grafana-owned TCP listeners, ignoring volatile ss columns."""
    found: set[tuple[str, int]] = set()
    for line in ss_output.splitlines():
        if not PROCESS_RE.search(line):
            continue
        fields = line.split()
        if len(fields) < 4:
            raise ValueError("malformed ss listener row for Grafana")
        found.add(endpoint(fields[3]))
    return found


def expected_endpoint(address: str, port: int) -> tuple[str, int]:
    item = endpoint(f"[{address}]:{port}" if ":" in address else f"{address}:{port}")
    if item[1] != port:
        raise ValueError("configured Grafana endpoint port mismatch")
    return item


def health_check(item: tuple[str, int], timeout: float = 2.0) -> bool:
    address, port = item
    host = f"[{address}]" if ":" in address else address
    request = urllib.request.Request(f"http://{host}:{port}/api/health", method="GET")
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.status == 200
    except (OSError, urllib.error.URLError, TimeoutError):
        return False


def wait_ready(
    expected: tuple[str, int],
    *,
    timeout: float = 30.0,
    interval: float = 0.5,
    run_ss=subprocess.check_output,
    check_health=health_check,
    clock=time.monotonic,
    sleep=time.sleep,
) -> None:
    deadline = clock() + timeout
    consecutive = 0
    while True:
        raw = run_ss(["ss", "-H", "-ltnp"], text=True, stderr=subprocess.DEVNULL)
        current = grafana_endpoints(raw)
        if current and current != {expected}:
            raise RuntimeError(
                "unexpected Grafana listening endpoint(s): "
                + ", ".join(sorted(render_endpoint(x) for x in current))
            )
        if current == {expected} and check_health(expected):
            consecutive += 1
            if consecutive == 2:
                return
        else:
            consecutive = 0
        if clock() >= deadline:
            raise TimeoutError(
                f"Grafana did not become ready at {render_endpoint(expected)} within {timeout:g}s"
            )
        sleep(min(interval, max(0.0, deadline - clock())))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="command", required=True)
    capture = sub.add_parser("capture", help="print the current Grafana endpoint")
    capture.add_argument("--port", type=int, default=3000)
    wait = sub.add_parser("wait", help="wait for endpoint and HTTP health")
    wait.add_argument("--expected", required=True, help="normalized IP:port captured before restart")
    wait.add_argument("--timeout", type=float, default=30.0)
    args = parser.parse_args(argv)
    try:
        if args.command == "capture":
            current = grafana_endpoints(
                subprocess.check_output(["ss", "-H", "-ltnp"], text=True, stderr=subprocess.DEVNULL)
            )
            selected = sorted(x for x in current if x[1] == args.port)
            if len(selected) != 1 or len(current) != 1:
                raise RuntimeError("expected exactly one Grafana TCP listener")
            print(render_endpoint(selected[0]))
        else:
            item = endpoint(args.expected)
            wait_ready(item, timeout=args.timeout)
            print(f"Grafana ready at {render_endpoint(item)}")
    except (OSError, ValueError, RuntimeError, TimeoutError) as exc:
        print(f"Grafana readiness check failed: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
