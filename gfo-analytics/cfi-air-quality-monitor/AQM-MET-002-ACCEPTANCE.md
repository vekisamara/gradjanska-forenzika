# AQM-MET-002 owner acceptance record

Record date: 2026-12-31

The owner reports one authorized live acquisition on `dva` using the FIX02 installation:

| Criterion | Result | Evidence supplied |
|---|---|---|
| LQBK request completed | PASS | HTTP 200 at `2026-12-31T17:08:56Z`; acquisition `a2234042-cd1f-4a24-b3be-7df0dda88a41` |
| METAR payload parsed | PASS | 4 reports |
| Evidence retained | PASS | 2 total archived acquisitions; 2 RAW blobs |
| Integrity verifier | PASS | owner reports integrity verification PASS, exit code 0 |
| Live access disabled after request | PASS | owner confirmed disabled after execution |
| Deployed FIX02 files match pin | PASS | owner reports byte-for-byte match against `a1597df645042f7958cfbb725a6a949fe594eb34` |
| Independent reproduction by development agent | NOT ASSESSED | No production access or repeat acquisition performed |

This acceptance is limited to the one-shot FIX02 acquisition. It does not assert a timer, session-independent execution, 24-hour coverage, or automated expiry; those are the target of AQM-MET-003 and remain unassessed until a separately authorized trial.
