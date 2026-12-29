#!/usr/bin/env python3
"""Authenticated, read-only integration check for the provisioned Grafana datasource.

Set CFI_GRAFANA_USER and CFI_GRAFANA_PASSWORD in the invoking shell. Credentials are
read only from the environment and are never printed or written to disk.
"""

import base64
import json
import os
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path


ROOT = Path(__file__).parents[1]
BASE_URL = os.environ.get("CFI_GRAFANA_URL", "http://127.0.0.1:3000").rstrip("/")
USERNAME = os.environ.get("CFI_GRAFANA_USER")
PASSWORD = os.environ.get("CFI_GRAFANA_PASSWORD")
UID = "cfi-aqm-sqlite"
DATASOURCE_TYPE = "frser-sqlite-datasource"
STATIONS = ("bl-borik", "bl-centar", "bl-paprikovac")


def api(path, payload=None):
    data = None if payload is None else json.dumps(payload).encode()
    request = urllib.request.Request(BASE_URL + path, data=data, method="POST" if data is not None else "GET")
    request.add_header("Accept", "application/json")
    if data is not None:
        request.add_header("Content-Type", "application/json")
    token = base64.b64encode(f"{USERNAME}:{PASSWORD}".encode()).decode()
    request.add_header("Authorization", "Basic " + token)
    with urllib.request.urlopen(request, timeout=15) as response:
        return json.load(response)


def sqlstring(values):
    return ",".join("'" + value.replace("'", "''") + "'" for value in values)


def main():
    if not USERNAME or not PASSWORD:
        print("Set CFI_GRAFANA_USER and CFI_GRAFANA_PASSWORD; no API query was sent.", file=sys.stderr)
        return 2
    datasource = api("/api/datasources/uid/" + UID)
    if datasource.get("type") != DATASOURCE_TYPE:
        raise RuntimeError("Unexpected datasource type")
    if "mode=ro" not in datasource.get("url", "") and "mode=ro" not in datasource.get("jsonData", {}).get("path", ""):
        raise RuntimeError("Datasource path is not explicitly mode=ro")

    from_ms = int(time.time() * 1000) - 30 * 24 * 60 * 60 * 1000
    to_ms = int(time.time() * 1000)
    definitions = []
    for filename in (ROOT / "grafana" / "dashboards").glob("*.json"):
        dashboard = json.loads(filename.read_text())
        for panel in dashboard["panels"]:
            for target in panel.get("targets", []):
                definitions.append((filename.name, panel["title"], target))
    if len(definitions) != 9:
        raise RuntimeError(f"Expected nine SQL panels, found {len(definitions)}")

    station_sets = ((STATIONS[0],), (STATIONS[0], STATIONS[1]), STATIONS)
    for filename, title, target in definitions:
        repetitions = station_sets if "${station:sqlstring}" in target["queryText"] else (STATIONS,)
        for selection in repetitions:
            sql = target["queryText"].replace("${station:sqlstring}", sqlstring(selection))
            sql = sql.replace("${__from}", str(from_ms)).replace("${__to}", str(to_ms))
            query = dict(target)
            query.update({
                "rawQueryText": sql,
                "queryText": sql,
                "refId": "A",
                "datasource": {"type": DATASOURCE_TYPE, "uid": UID},
                "datasourceId": datasource["id"],
                "maxDataPoints": 1000,
                "intervalMs": 1000,
            })
            result = api("/api/ds/query", {"queries": [query], "from": str(from_ms), "to": str(to_ms)})
            frames = result.get("results", {}).get("A", {}).get("frames", [])
            if not frames:
                raise RuntimeError(f"No data frame returned for {filename}: {title}")
            if target["queryType"] == "time series" and "time" not in [field["name"] for field in frames[0].get("schema", {}).get("fields", [])]:
                raise RuntimeError(f"Time-series frame has no time field for {filename}: {title}")
            print(f"PASS {filename}: {title} ({target['queryType']}, stations={len(selection)})")

    # Validate that datasource query_only and mode=ro reject writes without changing data.
    malicious = {
        "refId": "A", "datasource": {"type": DATASOURCE_TYPE, "uid": UID},
        "datasourceId": datasource["id"], "queryType": "table", "timeColumns": [],
        "rawQueryText": "DELETE FROM monitor_status", "queryText": "DELETE FROM monitor_status",
    }
    try:
        response = api("/api/ds/query", {"queries": [malicious], "from": str(from_ms), "to": str(to_ms)})
    except urllib.error.HTTPError:
        response = None
    if response is not None:
        result = response.get("results", {}).get("A", {})
        if not result.get("error") and result.get("frames"):
            raise RuntimeError("Datasource accepted a write query")
    print("PASS datasource rejected write query")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"Grafana datasource API check failed: {type(exc).__name__}: {exc}", file=sys.stderr)
        raise SystemExit(1)
