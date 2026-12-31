# AQM-MET-002 controlled METAR acceptance trial

Status: prepared only; not installed, enabled, or authorized for live access.

## Configuration and bounds

The runner is restricted to `LQBK`. It queries at most two recent hours, at most once every 15 minutes and at most 96 requests per UTC day. AWC 429/`Retry-After` and transport backoff are persisted in a source-local SQLite request gate. The example configuration is `deploy/metar_trial_config.example.json`; it sets `live_enabled: false`. Live access requires a deliberate owner-reviewed config change to `true`. There is no CLI override that bypasses this setting.

The API `hours` parameter is serialized as an integer. The adapter accepts only integer values 1 through 720 (the API history window is bounded to the available prior 30 days); the acceptance trial config further restricts it to 1 or 2. Fractional values are rejected without rounding. The AWC changelog records that METAR API `hours` input was restricted to integers, and its API guide documents up to 30 days of available data: [AWC changelog](https://aviationweather.gov/help/changelog/), [Data API guide](https://aviationweather.gov/data/api/).

The reference root defaults to `/var/lib/cfi-aqm-meteo`, separate from municipal evidence, municipal RAW, manifests, analytics and Grafana paths. The trial account must have write access only to this reference root and its config/code. Do not grant Grafana access to this root. `reference.sqlite3` uses SQLite rollback-journal mode with `synchronous=FULL`; this lets integrity verification open with `mode=ro` without creating WAL shared-memory files. Before publication, the runner fsyncs a pending journal containing the exact response bytes and acquisition metadata. It then archives the exact body as a content-addressed immutable blob and commits acquisition and observation rows in one SQLite transaction. On the next invocation, pending entries are hash-checked and replayed before a new HTTP request. A process interruption therefore retains enough material to finish publication idempotently. Corrected reports at the same source observation time have different raw-report hashes and remain distinct; `metar_report_acquisition` retains repeated sightings of an identical report.

## Proposed user service/timer

The `.proposed` unit files are templates only. They must be reviewed for the actual trial account and deployment paths. They do not replace or modify existing CFI-AQM units. Install the project under a dedicated directory and create a private config copy. Example after owner approval (run as the dedicated account, not with sudo):

```sh
install -d -m 0700 "$HOME/cfi-aqm-metar-reference" \
  "$HOME/.config/cfi-aqm-metar-reference" "$HOME/.config/systemd/user"
cp deploy/run_metar_reference.py "$HOME/cfi-aqm-metar-reference/"
cp -a src "$HOME/cfi-aqm-metar-reference/"
cp deploy/metar_trial_config.example.json \
  "$HOME/.config/cfi-aqm-metar-reference/config.json"
chmod 0600 "$HOME/.config/cfi-aqm-metar-reference/config.json"
```

Set the config root to the approved reference path. Keep `live_enabled` false during install and verify `--verify` works against the empty store. After owner explicitly authorizes the live trial, change only that private configuration value to `true`. Place the reviewed proposal units in `~/.config/systemd/user/` under names without `.proposed`, then:

```sh
systemctl --user daemon-reload
systemctl --user start cfi-aqm-metar-reference.service
systemctl --user status cfi-aqm-metar-reference.service
systemctl --user enable --now cfi-aqm-metar-reference.timer
```

No owner approval or deployment has occurred as part of this change. Do not enable the timer as part of development validation.

## 24-hour trial

Use `interval_seconds=900`, `max_calls_per_utc_day=96`, `history_hours=2`, and station `LQBK` only. The timer runs every 15 minutes; the persistent gate is authoritative if a timer fires early or after downtime. Trial window: 24 hours from the first accepted live acquisition. At the end, disable the timer, run the verifier, record request count, successful and failed acquisition count, unique report count, correction/revision count, raw blob count, SHA-256 verification result and the UTC trial bounds. Keep collected evidence until separately authorized retention action. No municipal comparison metric is promoted during the trial.

## Stop and rollback

Stop/rollback means disable and remove only the proposed reference timer/service. Preserve reference DB and RAW evidence:

```sh
systemctl --user disable --now cfi-aqm-metar-reference.timer
systemctl --user stop cfi-aqm-metar-reference.service
systemctl --user reset-failed cfi-aqm-metar-reference.service
```

After stopping the timer, set `live_enabled` to `false` in the private config so a manual service start cannot make another API request.

Then verify without contacting the API:

```sh
PYTHONPATH="$HOME/cfi-aqm-metar-reference/src" \
  python3 "$HOME/cfi-aqm-metar-reference/run_metar_reference.py" \
  --config "$HOME/.config/cfi-aqm-metar-reference/config.json" --verify
```

`--verify` calls the separate read-only verifier: it opens an existing database using SQLite URI `mode=ro`, sets `PRAGMA query_only=ON`, and never initializes the store or appends an audit row. It runs SQLite `integrity_check` and `foreign_key_check`, checks report/acquisition references and report hashes, hashes every referenced RAW blob, and detects missing, changed, unreferenced and pending files. Missing storage is `NOT_ASSESSED`; unsafe or inconsistent evidence is `FAIL`. If SQLite sidecars exist, the verifier returns `NOT_ASSESSED` instead of trying to recover or create journal state. Operational post-acquisition audit logging is a separate `verify_and_record_audit()` method that writes `integrity_check`; it is not used by `--verify`. Preserve a read-only copy of the report. Rollback does not delete data; any later evidence removal requires its own retention approval.

## Minimal owner-executed first acquisition

Only after owner authorization, the reviewed code is copied into the layout above, and the isolated reference root exists with the intended account ownership, use the private config path. The template limits collection to LQBK, two history hours, at least 15 minutes between requests and 96 requests per UTC day. This procedure makes one manual request and does not install or enable systemd units.

```sh
python3 -c 'import json,pathlib; p=pathlib.Path.home()/".config/cfi-aqm-metar-reference/config.json"; c=json.loads(p.read_text()); c["live_enabled"]=True; p.write_text(json.dumps(c,indent=2)+"\n"); p.chmod(0o600)'
/usr/bin/python3 "$HOME/cfi-aqm-metar-reference/run_metar_reference.py" \
  --config "$HOME/.config/cfi-aqm-metar-reference/config.json"
python3 -c 'import json,pathlib; p=pathlib.Path.home()/".config/cfi-aqm-metar-reference/config.json"; c=json.loads(p.read_text()); c["live_enabled"]=False; p.write_text(json.dumps(c,indent=2)+"\n"); p.chmod(0o600)'
/usr/bin/python3 "$HOME/cfi-aqm-metar-reference/run_metar_reference.py" \
  --config "$HOME/.config/cfi-aqm-metar-reference/config.json" --verify
```

Do not run the acquisition command without separate owner approval. A failed request preserves a non-empty HTTP error response and its source-local backoff.

## FIX02 patch procedure for the existing `dva` installation

This is a code-only patch for the existing `cfi-meteo` deployment. It does not recreate or change the account, configuration, reference DB, RAW archive or request-gate DB. The archived HTTP 400 acquisition `f6833028-228c-4321-9e3a-08e8b361cc6d` remains untouched. Copy `deploy/metar-hours-integer-fix02.patch` from the reviewed commit to `/tmp/cfi-aqm-metar-hours-fix02.patch` on `dva`, then the owner may run:

```sh
sudo patch --dry-run --batch -p1 -d /opt/cfi-aqm-metar-reference \
  < /tmp/cfi-aqm-metar-hours-fix02.patch
sudo patch --batch --backup --suffix=.pre-fix02 -p1 \
  -d /opt/cfi-aqm-metar-reference < /tmp/cfi-aqm-metar-hours-fix02.patch
sudo -u cfi-meteo env PYTHONPYCACHEPREFIX=/tmp/cfi-meteo-pycache \
  /usr/bin/python3 -m py_compile \
  /opt/cfi-aqm-metar-reference/run_metar_reference.py \
  /opt/cfi-aqm-metar-reference/src/cfi_aqm_sources/metar.py
sudo -u cfi-meteo /usr/bin/python3 \
  /opt/cfi-aqm-metar-reference/run_metar_reference.py \
  --config /etc/cfi-aqm-meteo/config.json --verify
```

The first command must report both patch files as applicable before the second command is run. The last command is read-only and makes no network request. If the patch must be rolled back, restore only the two `.pre-fix02` Python files; leave `/etc/cfi-aqm-meteo/config.json`, `/var/lib/cfi-aqm-meteo`, the archived response and request-gate history intact. Do not rerun acquisition after patching unless the owner separately authorizes another live request.

## Evidence and comparison controls

Observation time (`obsTime`) is stored separately from report time, API receipt time and acquisition times. Exact source bytes and response SHA-256 are retained. Exact repeated reports deduplicate; changed `COR` reports remain revisions. RH is explicitly derived from temperature/dewpoint and not a separate measurement. Municipal, METAR and RHMZRS namespaces remain separate. `meteo_compare.py` emits no validated bias/MAE/RMSE/correlation unless all semantic, unit, averaging, timestamp and location gates are explicitly satisfied; no timezone is inferred from acquisition correlation.
