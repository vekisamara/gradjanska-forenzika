#!/usr/bin/env python3
"""Validate Grafana bind profiles without changing host networking."""

import argparse
import ipaddress
import json
import subprocess
import sys


def local_ipv4_addresses():
    result = subprocess.run(
        ["ip", "-j", "-4", "addr", "show"],
        check=True,
        text=True,
        capture_output=True,
    )
    interfaces = json.loads(result.stdout)
    return {
        ipaddress.ip_address(info["local"])
        for interface in interfaces
        for info in interface.get("addr_info", [])
        if info.get("family") == "inet" and "local" in info
    }


def resolve_bind_address(profile, address=None, local_addresses=None):
    profile = profile.upper()
    if profile == "LOOPBACK":
        if address:
            raise ValueError("LOOPBACK profile does not accept an address")
        return "127.0.0.1"
    if profile != "LAN":
        raise ValueError("profile must be LOOPBACK or LAN")
    if not address:
        raise ValueError("LAN profile requires an explicit local IPv4 address")
    parsed = ipaddress.ip_address(address)
    if parsed.version != 4 or parsed.is_loopback or parsed.is_unspecified or parsed.is_multicast:
        raise ValueError("LAN address must be a usable non-loopback local IPv4 address")
    if local_addresses is None:
        local_addresses = local_ipv4_addresses()
    normalized = {ipaddress.ip_address(item) for item in local_addresses}
    if parsed not in normalized:
        raise ValueError("LAN address is not assigned to a local interface")
    return str(parsed)


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("profile", choices=("LOOPBACK", "LAN"))
    parser.add_argument("address", nargs="?")
    args = parser.parse_args(argv)
    try:
        print(resolve_bind_address(args.profile, args.address))
    except (ValueError, OSError, subprocess.CalledProcessError, json.JSONDecodeError) as exc:
        print(f"Invalid Grafana bind profile: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
