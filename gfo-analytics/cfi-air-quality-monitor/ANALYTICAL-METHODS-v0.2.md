# CFI-AQM analytical methods and evidence labels v0.2

## Evidence boundaries

- **Observation:** a value and raw source label copied from a valid, hashed acquisition. The Grafana layer does not edit it.
- **Analytical finding:** a deterministic, versioned calculation over identified normalized samples. A finding must state the selected stations/fields, time bounds, UTC eligibility, unit-contract state, row counts, exclusions, method, and code revision.
- **Hypothesis:** a question to test. It is not a finding and must list plausible alternatives.
- **Verified conclusion:** a finding independently reviewed against the cited evidence and methods. No conclusion about Eko Toplane is currently verified.

No LLM is used to create chart values, filtering, calculations, findings, or conclusions. Optional AI assistance may only help a researcher navigate already published methods and must not alter evidence or decide a result.

## Time and deduplication

1. Keep the original `source_time_raw`, `first_seen_utc`, acquisition requested/completed timestamps, and analytical sync timestamp as distinct fields.
2. Pollution trend queries use `source_time_utc` only for rows classified `unambiguous_local_time`. Ambiguous, nonexistent, and unparsable labels remain visible in the diagnostic table with status and are excluded from UTC-range charts.
3. Time-series input is `period='current'`. It selects one deterministic latest revision for each `(station, field, source_time_utc)` by greatest `sample_id`. Repeated acquisition links do not duplicate a point. All revisions and acquisition links remain in the diagnostics layer.
4. The numeric `time` column is UTC Unix epoch seconds for the source observation time. Dashboard-local display timezone is `Europe/Sarajevo`.
5. No missing values are interpolated. A NULL plot-break marker is inserted when consecutive valid observations for a series are more than 900 seconds apart (three expected five-minute collection intervals). This is a visualization delimiter, not a measured value.

## Unit and comparability gate

`measurement-contract-v0.2.csv` is the machine-readable register. A row is eligible for thresholds, conversions, or quantitative cross-station analysis only when its confirmation status is `CONFIRMED`, its unit and averaging period are non-empty, and all compared rows match those semantics. The current rows are `UNCONFIRMED`; therefore dashboards show raw numbers, no health thresholds, no unit conversion, and no computed cross-station differences or correlations. Side-by-side/overlaid traces, where shown, are explicitly marked provisional raw numeric observations.

## Eko Toplane research protocol

**Hypothesis to investigate:** during independently documented Eko Toplane operating windows, Borik observations may differ from the two comparison stations under comparable meteorological conditions.

The hypothesis is not currently testable from the available feed alone. Required prerequisites are confirmed pollutant units/averaging periods; validated source-time semantics; meteorological units and wind direction convention; facility location and operating-period records; and a predeclared comparison window. Plausible alternatives include traffic, residential heating, regional transport, inversions, humidity/temperature effects, and instrument/site differences.

When prerequisites are met, a reproducible analysis should publish a versioned SQL/Python method, input sample IDs and payload digests, excluded-row counts, time window, station comparability checks, descriptive distributions, uncertainty, and a sensitivity analysis. Association remains an analytical finding and is not proof that a facility caused a concentration.

## Current status

- Observation collection and evidence integrity remain governed by the existing collector and are independent of this analytical layer.
- The endpoint's 14 current cell fields are available for the three observed stations, but endpoint-specific unit and averaging metadata are not established.
- No wind rose, health threshold, interpolated reading, causal claim, or verified source attribution is presented.
- Any unavailable field is omitted from generated trend panels; no empty pollutant chart is generated.
