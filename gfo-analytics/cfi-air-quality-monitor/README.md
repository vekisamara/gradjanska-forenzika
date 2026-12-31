# CFI Air Quality Monitor — Banja Luka

**CFI-AQM | v0.1 | 2026-12-29 | status: prototip, nije validirani standard**

Pilot kontinuiranog građanskog monitoringa kvaliteta ambijentalnog vazduha, sa posebnim istraživačkim fokusom na sistem daljinskog grijanja i najavljeni monitoring emisija Eko toplana Banja Luka. Operativni cilj je pouzdano i ponovljivo prikupljanje javno objavljenih mjerenja prije i poslije eventualnog uvođenja kontinuiranog mjerenja emisija na postrojenju.

## Dokumenti

- [BASELINE-v0.1.md](BASELINE-v0.1.md) — obuhvat, metodologija i arhitektura.
- [CODEx-TASK-001.md](CODEX-TASK-001.md) — zadatak za instalaciju i razvoj na namjenskom stalno uključenom računaru.
- [sources.json](sources.json) — registar javnih izvora i koordinata.
- [DATA-CONTRACT-v0.1.md](DATA-CONTRACT-v0.1.md) — podaci, provenijencija, deduplikacija i validacija.
- [ACCEPTANCE-v0.1.md](ACCEPTANCE-v0.1.md) — kriterijumi testiranja i izvještavanja.
- [fixtures/synthetic-blaq.json](fixtures/synthetic-blaq.json) — sintetički testni primjer (nije stvarno mjerenje).

## AQM-003A PurpleAir adapter prototype

- [AQM-003A-BASELINE-v0.1.md](AQM-003A-BASELINE-v0.1.md) — API, troškovi/kvote, pokrivenost i integracioni postupak.
- [PURPLEAIR-PROVENANCE-v0.1.md](PURPLEAIR-PROVENANCE-v0.1.md) — RAW hash, lineage i sanitizovani acquisition metadata.
- `src/cfi_aqm_sources/` — provider-neutral interface and PurpleAir prototype; live API disabled by default.
- `fixtures/purpleair/sensors-data.synthetic.json` — synthetic test response, not live data.

## Veza sa CFI

GFO Analytics: RAW → NORMALIZED → DERIVED → INTERPRETED. Evidence stays / Findings travel. AI može pomoći pri analizi i pripremi pitanja; ne proglašava krivicu, prekoračenje propisa ili izvor zagađenja. Razvoj je nezavisan od CFI Academy, CFI Desk, CFI Newsdesk i drugih aktivnih servisa.

## Ograničenja

Javni gradski endpoint je ručno testiran 29.12.2026. i vratio je tri gradske stanice. To nije garancija stabilnosti interfejsa, javne licence za masovnu redistribuciju, potpunosti istorijskih podataka niti konačne validacije mjerenja. Automatsko prikupljanje još nije instalirano niti pokrenuto ovim commitom. Sirovi podaci, lokalni logovi, konfiguracije sa tajnama i informacije o pristupu računaru ne pripadaju javnom Git repozitoriju.

Povezani članak: [Budućnost gradskog grijanja](https://analize.gradjanskaforenzika.org/banja-luka-buducnost-gradskog-grijanja/).
