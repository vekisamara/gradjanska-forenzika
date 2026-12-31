# MCV-002 empirical findings report

Date: 2026-12-31
Data scope: existing sanitized analytics DB, read-only
Production data run: **NOT ASSESSED**

## What is established

- The owner confirms that the FIX01 screenshots show the provisioned dashboard, `NOT ASSESSED` states, 18 numeric station cards, detailed tables, and methodological notices. This visual acceptance is recorded in PR #23. It does not establish live service health, refresh behavior, historical completeness, or data correctness beyond what the screenshots display.
- The source feed schema and measurement-contract evidence are documented in `MCV-001-FINDINGS.md` and `MCV-001-EVIDENCE-REGISTER.csv`. All 42 station/field contracts remain `UNCONFIRMED` pending adequate operator/source evidence.
- The new audit is deliberately read-only and does not change original observations, RAW evidence, manifests, production services, or the measurement-contract register.

## Empirical results: NOT ASSESSED

No accumulated-history statistics are reported here because the available development identity cannot read the production analytics copy and non-interactive sudo requires owner authentication. Publishing invented or fixture-derived numbers as production findings would violate the evidence boundary. Run the owner command in `MCV-002-BASELINE-v0.1.md` to produce private aggregate output.

The script will calculate, by station, field, and feed slot:

- raw numeric minimum, maximum, arithmetic mean, median, sample standard deviation, and p10/p25/p50/p75/p90/p95;
- number of distinct source timestamp slots, reacquired revisions collapsed, missing cells, nonempty nonnumeric cells, and zero values;
- adjacent equal-value counts and longest run, using one latest revision per source timestamp;
- local-wall source-label update interval distribution;
- candidate IQR/modified-z anomaly counts with no removal;
- exact-source-label paired cross-station Pearson correlation and raw-unit difference summaries;
- numeric wind-direction values associated with zero wind-speed records;
- source-label residual distributions versus first-seen/requested/completed acquisition times under UTC and Europe/Sarajevo hypotheses;
- existing MCV-001 timestamp audit results; and
- side-by-side current/previous-hour/previous-day slot summaries without interpreting slot labels as averaging periods.

These are descriptive diagnostics, not contract confirmation, sensor validation, source attribution, or air-quality health interpretation. Outliers are candidates only. Correlation does not establish equivalence or causation. Exact wall-time label matching may fail to pair valid asynchronous samples and does not resolve DST folds.

## Specific investigation disposition

| Requested investigation | Status | Interpretation boundary |
|---|---|---|
| Borik/Centar/Paprikovac wind-speed differences | NOT ASSESSED | Raw scale summaries and exact-label differences only; wind unit/window unconfirmed |
| Wind direction when speed equals zero | NOT ASSESSED | Raw direction value distribution; calm encoding and direction convention unconfirmed |
| Temperature differences | NOT ASSESSED | Raw numeric comparison; unit, sensor and comparability unconfirmed |
| Pollutant values unchanged on successive source observations | NOT ASSESSED | Script reports adjacent repeats after source-slot deduplication; source timestamp meaning remains unknown |
| Current/previous-hour/previous-day behavior | NOT ASSESSED | Descriptive per-slot summaries only; no averaging-window inference |
| MCV-001 accumulated-history timestamp audit | NOT ASSESSED | Included in owner command output; any timezone result is a hypothesis |

## Prioritized operator questions

1. Define exactly what each `current`, `previous_hour`, and `previous_day` cell means, including period boundaries, statistic, update cadence, and whether old slots are recomputed or frozen.
2. For each station and field, provide units, averaging/integration interval, instrument/model, quality flags, invalid sentinels, and whether a zero is valid.
3. Define the source timestamp clock and event (measurement time, interval end, or publication time), UTC offset, DST fold/gap behavior, and synchronization source.
4. For wind, state speed unit/window, direction-from or direction-to, north reference, encoding during calm, and whether direction and speed refer to the same interval.
5. Explain unchanged pollutant values: native instrument resolution, rounding, cache behavior, persistence/last-good-value policy, and recalculation/correction behavior.
6. Confirm station equipment/configuration history, classification, siting, and any field mapping changes over the collected period.

Detailed question wording and evidence requested are in `MCV-002-OPERATOR-QUESTIONS.md`.

## Contract disposition

No `UNCONFIRMED` contract changes state based on plausible ranges, empirical correlations, repeat rates, or timestamp residuals. Any future promotion must be field/station-specific and supported by authoritative current operator documentation or written operator confirmation, recorded with source reference and effective date.
