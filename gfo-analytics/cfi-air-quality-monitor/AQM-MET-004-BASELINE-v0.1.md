# AQM-MET-004 — Meteorological Reference Dashboard

Status: development candidate; no production deployment performed.

## Scope and isolation

The dashboard reads only the separate sanitized METAR analytics publication at `/var/lib/cfi-aqm-meteo-analytics/metar-analytics.sqlite3` through datasource UID `cfi-aqm-metar-sqlite`. The METAR evidence database remains a separate input and is opened `mode=ro`; a consistent read is captured with SQLite's Backup API. The publisher projects allow-listed observation and acquisition fields into a same-filesystem `.staging` directory with mode 0700, validates it, then atomically replaces the prior analytics file. Grafana cannot traverse staging at any point. It does not copy evidence RAW files, RAW paths, request URLs, the request gate or service configuration. Grafana must receive read-only access to the analytics directory/file only.

The publisher accepts a `.staging` directory owned by its service identity with mode 0700 or 2700; effective owner-only access is required, and no chmod is needed when setgid inheritance yields 2700.

The active MET-003 trial is out of scope and must remain unchanged. This branch adds no service/timer activation and makes no API request.

## Source and time semantics

All charts use the AWC `obsTime` epoch as UTC source observation time. `requested_at_utc` and `completed_at_utc` are kept in the acquisition event table and are never used as observation time. Repeated retrievals map to a single `metar_report` identity; corrected reports with different report hashes at the same observation epoch remain distinct revisions. Latest-value cards choose the latest source observation; for a corrected same-time report, greatest local `report_id` is used as deterministic last-seen revision order.

AWC's published OpenAPI schema identifies the JSON `altim` field as an altimeter setting in hectopascals (`https://aviationweather.gov/data/schema/openapi.yaml`, METAR response schema). The JSON field is independent of raw report's Q#### (hPa) or A#### (inHg) representation. The parser now labels that API field hPa and retains its original numeric value. It is described as an altimeter setting, not station pressure. Wind is originally retained in knots; analytics additionally publishes m/s using `knots × 0.514444`. Relative humidity is derived from source temperature/dew point and is explicitly labelled derived. METAR direction is from true north; calm and VRB are presented as categorical states, not north/zero direction observations.

## Contents

- `grafana/dashboards/banja-luka-meteorological-reference.json`: provisioned dashboard, UID `banja-luka-meteorological-reference`.
- `grafana/provisioning/datasources/cfi-aqm-metar.yaml`: dedicated read-only SQLite datasource.
- `src/metar_analytics.py`: standalone standard-library snapshot and sanitized publication logic. It is deliberately outside `cfi_aqm_sources`, whose package initializer imports the unrelated acquisition adapters.
- `deploy/sync_metar_analytics.py`: command-line publication runner.

Dashboard default is the last 24 hours, UTC, with 5 minute refresh. Latest-value cards explicitly operate independently of dashboard time range; historical panels filter by source observation epoch. Repeated fetches are represented in acquisition counts only. Report revisions remain separately counted.

## Access boundary

Before deployment, provision a dedicated directory readable by Grafana and writable by only the publishing service. Grafana must not be able to traverse `/var/lib/cfi-aqm-meteo` or read its `reference.sqlite3`, RAW tree, pending journals, request-gate DB or `/etc/cfi-aqm-meteo/config.json`. The analytics file mode is 0640; directory owner/group and ACL must be reviewed for the actual Grafana identity. Do not use symlinks to expose the source store.

LQBK is an independent aerodrome terminal reference and is not ground truth for municipal station values. No municipal measurements, contracts or dashboards are modified.
