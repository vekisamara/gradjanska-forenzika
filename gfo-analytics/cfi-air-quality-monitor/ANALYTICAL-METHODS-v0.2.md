# CFI-AQM analytical methods and evidence labels v0.2

## Evidence boundaries

- **Observation:** a value and source timestamp label copied from a valid, hashed acquisition. Grafana does not edit it.
- **Analytical finding:** a deterministic, versioned calculation over identified normalized samples. A finding states selected stations/fields, time bounds, eligibility, unit-contract state, row counts, exclusions, method, and code revision.
- **Hypothesis:** a question to test, not a finding; it lists plausible alternatives.
- **Verified conclusion:** a finding independently reviewed against cited evidence and methods. No conclusion about Eko Toplane is verified.

No LLM creates chart values, filtering, calculations, findings, or conclusions. Optional AI assistance may only help navigate published methods; it may not alter evidence or decide results.

## Timestamp semantics

The feed provides a naive `DD-MM-YYYY HH:MM:SS` label without an offset or source timezone contract. The previously used `Europe/Sarajevo` mapping is an assumption, not confirmed source metadata. The analytics transform therefore stores `source_time_utc=NULL` and status `timezone_unconfirmed` for parseable labels. Invalid strings are `unparsed`. DST parsing under a presumed zone does not establish the feed's timezone semantics.

Until a supporting endpoint/operator document establishes the source timezone and DST convention:

- Pollution charts use `first_seen_utc`, explicitly labelled as collector first-seen time. This is not represented as source observation time.
- Latest tables order parseable source wall-clock labels, then use deterministic sample revision order for ties. They show source label and first-seen/last-received timestamps separately. Source observation age is **NOT ASSESSED**.
- The diagnostic table preserves `source_time_raw`, status, `first_seen_utc`, acquisition time, payload digest, sample ID, and raw/numeric values.
- Repeated acquisition links do not multiply chart points because trend queries do not join them. Distinct sample revisions remain visible as first-seen events; no correction is collapsed into an apparent independent source instant.

## Gaps and freshness

A NULL plot-break marker is inserted when adjacent first-seen points are more than 900 seconds apart. This is an operational display heuristic based on the configured collection interval, not a verified publication cadence and not a measured value. “Fresh” and “stale” labels describe first-seen/acquisition monitoring only; they do not claim source measurement freshness while source timezone semantics are unconfirmed.

## Unit and comparability gate

`deploy/measurement-contract-v0.2.csv` is the machine-readable register. A row is eligible for thresholds, conversions, or quantitative cross-station analysis only when its confirmation status is `CONFIRMED`, and its unit and averaging period are both non-empty and match the compared rows. The current 42 entries are `UNCONFIRMED`; dashboards show raw numbers and do not enable thresholds, conversions, or computed differences/correlations. Side-by-side traces remain explicitly raw and non-evidentiary for cross-station comparability.

## Eko Toplane research protocol

**Hypothesis:** during independently documented Eko Toplane operating windows, Borik observations may differ from comparison stations under comparable meteorological conditions. The hypothesis is not currently testable from the feed alone. Prerequisites include confirmed source timezone/DST semantics, pollutant units/averaging periods, meteorological units and wind direction convention, facility location and operating records, and a predeclared comparison window. Alternatives include traffic, residential heating, regional transport, inversions, humidity/temperature, and instrument/site differences.

When prerequisites are met, a reproducible analysis should publish versioned SQL/Python, input sample IDs and payload digests, exclusions, time window, comparability checks, descriptive distributions, uncertainty, and sensitivity analysis. Association is not proof of causation.

## Deferred work

Rolling averages, spatial differential/heatmap analysis, verified health thresholds, external meteorological sources, and wind/pollution roses are not delivered by this correction. They remain gated on documented semantics and a separate review.
