# AQM-MET-002 controlled METAR acceptance trial

Status: prepared only; not installed, enabled, or authorized for live access.

## Configuration and bounds

The runner is restricted to `LQBK`. It queries at most two recent hours, at most once every 15 minutes and at most 96 requests per UTC day. AWC 429/`Retry-After` and transport backoff are persisted in a source-local SQLite request gate. The example configuration is `deploy/metar_trial_config.example.json`; it sets `live_enabled: false`. Live access requires a deliberate owner-reviewed config change to `true`. There is no CLI override that bypasses this setting.

The reference root defaults to `/var/lib/cfi-aqm-meteo`, separate from municipal evidence, municipal RAW, manifests, analytics and Grafana paths. The trial account must have write access only to this reference root and its config/code. Do not grant Grafana access to this root. `reference.sqlite3` uses SQLite WAL plus `synchronous=FULL`. Before publication, the runner fsyncs a pending journal containing the exact response bytes and acquisition metadata. It then archives the exact body as a content-addressed immutable blob and commits acquisition and observation rows in one SQLite transaction. On the next invocation, pending entries are hash-checked and replayed before a new HTTP request. A process interruption therefore retains enough material to finish publication idempotently. Corrected reports at the same source observation time have different raw-report hashes and remain distinct; `metar_report_acquisition` retains repeated sightings of an identical report.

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

The verifier runs SQLite `integrity_check` and `foreign_key_check`, hashes every referenced RAW blob, detects missing/changed blobs and reports unreferenced content-addressed files left by interrupted publication. A `FAIL` blocks further use pending investigation. Preserve a read-only copy of the report. Rollback does not delete data; any later evidence removal requires its own retention approval.

## Evidence and comparison controls

Observation time (`obsTime`) is stored separately from report time, API receipt time and acquisition times. Exact source bytes and response SHA-256 are retained. Exact repeated reports deduplicate; changed `COR` reports remain revisions. RH is explicitly derived from temperature/dewpoint and not a separate measurement. Municipal, METAR and RHMZRS namespaces remain separate. `meteo_compare.py` emits no validated bias/MAE/RMSE/correlation unless all semantic, unit, averaging, timestamp and location gates are explicitly satisfied; no timezone is inferred from acquisition correlation.
