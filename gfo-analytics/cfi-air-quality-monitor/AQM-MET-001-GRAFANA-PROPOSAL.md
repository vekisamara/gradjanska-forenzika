# AQM-MET-001 proposed Grafana comparison dashboard

**Status:** proposal only; no provisioned dashboard JSON and no deployment

Suggested title: **CFI-AQM — Municipal vs Meteorological References**.

## Panels

1. **Reference station status** — LQBK latest METAR time/age, report type/revision, missing fields and acquisition/archive integrity. Keep RHMZRS Banja Luka as a distinct station/source card. Show Open-Meteo only in a separately labelled model panel.
2. **Temperature comparison** — three municipal station series and LQBK/RHMZRS series on the same panel only after unit/time-window alignment passes. Until then, use small multiples with each raw source label and a prominent `NOT COMPARABLE YET` gate.
3. **Humidity and wind** — observed municipal values, observed reference values, and METAR-derived RH on distinct series. Show source units, wind averaging semantics, direction convention and timestamp on tooltips. Never blend METAR pressure setting with municipal pressure or RHMZ station pressure without confirming definitions.
4. **Difference diagnostics** — municipal-minus-reference residual, validated MAE/RMSE/bias and temporal correlation only when the evidence gate is complete and enough aligned pairs exist. Otherwise show candidate pair counts and the exact blocking reason without metrics.
5. **Diurnal view** — day/night residual distributions only after the same validation gate; display local time zone and sample counts.
6. **Provenance table** — source, independent station ID, observation UTC/raw time, acquisition time, raw response digest, correction status, field/unit and derivation marker.

## Safety and evidence labels

- Use separate source names/colors and never relabel LQBK as a Banja Luka city average.
- Identify METAR RH as derived; display its temperature/dew-point inputs.
- Keep municipal data unchanged and its contract status unchanged.
- Display correlation as temporal association, not causal evidence.
- Mark Open-Meteo as grid/model output with dataset and grid resolution; do not put it in an observed-station legend group.
- Datasource access is read-only to a separate derived comparison DB. No production datasource, provisioning, network, collector or timer changes are part of this proposal.
