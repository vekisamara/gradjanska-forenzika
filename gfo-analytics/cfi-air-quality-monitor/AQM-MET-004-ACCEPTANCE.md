# AQM-MET-004 acceptance record

## Development validation

- [x] Analytics source opened with SQLite URI `mode=ro`; source snapshot produced through SQLite Backup API.
- [x] Standalone analytics publication validates `PRAGMA integrity_check` and atomically replaces only after success.
- [x] Analytics projection excludes response RAW paths, full API request URLs, error details, request gate and service configuration.
- [x] Repeated retrieval maps to one observation with acquisition count retained; corrected reports remain revisions.
- [x] Wind conversion retains knots and explicitly derives m/s; missing values remain NULL; calm/variable states are separate.
- [x] AWC JSON `altim` unit is hPa independent of A/Q raw report encoding.
- [x] Grafana datasource URI is read-only and dashboard query targets are pinned to its dedicated UID.
- [x] All provisioned dashboard SQL runs against synthetic analytics data.
- [x] Failed source publication leaves the previous target byte-identical.
- [x] Relocated CLI layout starts without `PYTHONPATH`.
- [x] Proposed service and timer pass `systemd-analyze verify` in the local systemd parser.
- [x] Existing accepted METAR adapter and reference-store tests pass alongside the new dashboard tests.

## Production / owner acceptance

- NOT ASSESSED — production publisher, filesystem permissions and Grafana datasource have not been installed or exercised on `dva`.
- NOT ASSESSED — MET-003 trial remains active; its first automatic acquisition and final acceptance are outside this change.
- NOT ASSESSED — Grafana UI rendering and datasource API execution on the deployed Grafana instance.
- NOT ASSESSED — production filesystem denial checks proving Grafana cannot traverse source DB, RAW or credential paths.

No production file, systemd unit, timer, Grafana configuration, collector or evidence was changed. No additional live API request was made.
