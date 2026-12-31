# MCV-002 questions for the municipal monitoring operator

Please answer using the current API and installed instruments and identify effective dates where equipment or configuration changed.

## Priority 1 — meaning of the three source slots

1. What exact statistic and interval does each `current`, `previous_hour`, and `previous_day` value represent for every field? Give interval start/end conventions, whether the value is instantaneous, mean, maximum, minimum, or another statistic, and whether slots are rolling or fixed clock periods.
2. How often are the slots refreshed? Can a slot's value be revised after first publication, and does an unchanged value mean the same measured value, rounding to display resolution, cached/last-good data, or no new valid measurement?

## Priority 2 — field contract and quality rules

3. For each field at each station, what is the exact unit and instrument/model/method? State native resolution, precision/rounding, calibration and quality status.
4. What values encode missing, invalid, below detection, above range, instrument maintenance, or stale/held-last-value states? Is numeric zero valid for each field?
5. Are pollutant values transformed, corrected, smoothed, rounded, or aggregated before the public API publishes them? If yes, provide formula/version, inputs, effective date, and how original instrument output is retained.

## Priority 3 — time and wind

6. Which clock generates the source timestamp (instrument, station gateway, or server), and does it denote sampling time, interval end, or publication time? State timezone/UTC offset, NTP source, DST repeated-hour fold rule, nonexistent-hour handling, and any known clock corrections.
7. For wind speed, specify unit, averaging/gust window, and calm threshold. For direction, specify unit, direction-from versus direction-to, true/grid/magnetic north reference, resolution, calm encoding, and synchronization with the speed observation.

## Priority 4 — station history and comparability

8. Identify each station's device and inlet/siting configuration over time, its applicable traffic/background/industrial classification, and maintenance/calibration periods.
9. List station moves, sensor replacements, field-index changes, software/API changes, and periods when data were backfilled or values were held.
10. Confirm whether matching source timestamp strings across stations identify comparable measurement windows. If not, provide the alignment key or interval metadata.

Written answers should be attributable to the responsible operator and versioned or dated. Empirical MCV-002 summaries can prioritize these questions but cannot substitute for those confirmations.
