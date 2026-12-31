# AQM-MET-003 focused validation

Validation performed in an isolated temporary directory. No production service was installed or enabled and no live API request was made.

| Check | Result | Evidence |
|---|---|---|
| Systemd service/timer syntax | PASS | `systemd-analyze verify` for collection and rendered absolute expiry units |
| Session-independent service shape | PASS | System service runs as `cfi-meteo`; oneshot timer; persistent 15-minute schedule |
| Concurrency gate | PASS | Two simultaneous reservation attempts yield one accepted request and one rejected request |
| Bounded expiry guard | PASS | Expired trial exits before creating evidence storage or making a request |
| Expiry action | PASS | Expired config is atomically switched off and collection timer stop/disable calls are issued |
| Trial summary | PASS | Counts, revisions, request-gate cap and UTC coverage report correctly; DB and filesystem hashes remain unchanged |
| Pinned payload manifest and unit dry run | PASS | `install_metar_trial.py --payload-root .` validates payload and units without changing files/services |
| Live 24-hour service trial on `dva` | NOT ASSESSED | No production deployment or timer activation performed |

Focused command: `python3 -m unittest tests.test_metar_trial_systemd -v` — 6 tests passed. `compileall` and `git diff --check` also passed.
