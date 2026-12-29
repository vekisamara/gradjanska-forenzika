# CFI-AQM — Data contract v0.1

## RAW

Svaki pokušaj ima acquisition_id (UUID), source_id, requested_at_utc, completed_at_utc, HTTP status ili error code, URL bez tajni, response content type, byte_count, SHA-256 i relativnu putanju do sadržaja ako postoji, collector_version i validation_status. Čuvati originalne bajtove tijela, ne pretty-printed JSON. Deduplikacija sadržaja dopuštena preko SHA-256; acquisition zapisi ostaju zasebni. Na neuspjeh zapisati uzrok, bez lažnog sadržaja. Ne spremati autentifikacione headere/kolačiće u metapodatke. Verifikuj hash nakon pisanja. Ako nema dovoljno diska, eksplicitna greška i signal vlasniku, bez automatskog brisanja.

## Gradski format (opažen 29.12.2026, nije formalni API ugovor)

Root: ok (bool), stations (array); svaki element name (naziv), time (prikaz vremena), index, values, drivers, categories, series (array tačno tri perioda u posmatranom kodu). Interpretacija perioda u javnom JS: 0 current, 1 previous_hour, 2 previous_day. Svaki period ima time i cells sa 14 pozicija. Promjenu dužine ili rasporeda označiti kao schema_mismatch i ne normalizovati pogrešno.

| indeks | polje | radna jedinica / napomena |
|---:|---|---|
| 0 | CO | provjeriti (RHMZ izvještaji CO mg/m³; ne pretpostavljati za endpoint) |
| 1 | O3 | µg/m³ |
| 2 | SO2 | µg/m³ |
| 3 | NO2 | µg/m³ |
| 4 | NO | provjeriti |
| 5 | PM2.5 | µg/m³ |
| 6 | PM10 | µg/m³ |
| 7 | čađ | provjeriti |
| 8 | buka | provjeriti |
| 9 | temperatura | provjeriti |
| 10 | vlažnost | provjeriti |
| 11 | atmosferski pritisak | provjeriti (ne pretpostavljati skalu) |
| 12 | brzina vjetra | provjeriti jedinicu |
| 13 | smjer vjetra | provjeriti konvenciju i jedinicu |

Polja 1,2,3,5,6 označena su kao µg/m³ u javnom JS prikazu; druge jedinice potvrditi na zvaničnoj dokumentaciji ili od operatora. values/categories/index odnose se na prethodni sat u posmatranom prikazu; ne pripisivati ih ostalim periodima. AQI nije pravna ocjena. Sačuvati naziv stanice, originalno vrijeme i ćelije kao tekst/JSON paralelno s brojčanim parsiranjem gdje je izvodljivo. Ne konvertovati nepoznate jedinice. Izvorni nazivi: Центар, Паприковац, Борик. Alias Latin/Cyrillic samo uz eksplicitnu mapu.

## NORMALIZED model

- station: station_id, source_id, source_station_name, label, coords i provenance; stable IDs bl-centar, bl-borik, bl-paprikovac, bl-lazarevo.
- observed_sample: sample_id, station_id, period, source_time_raw, parsed_local_time, UTC timestamp samo kad nedvosmisleno, timezone_basis, interval/window status, parser_version, payload_digest, first_seen_utc, source_quality (provisional/validated/unknown), quality_flags.
- observation: sample_id, parameter_code, raw_value, numeric_value nullable, unit(nullable), validity/flag. Preserve exact decimal text; ne pretvarati nul-vrijednosti u nestalo; ne pretvarati NULL u nulu.
- sample_acquisition: sample_id, acquisition_id; isti uzorak u više preuzimanja treba povezati; ista logička oznaka (source, station, period, timestamp, eventualna DST disambiguacija) i izmijenjeni sadržaj stvara novu reviziju, bez prepisivanja.
- RAW → NORMALIZED reproducibilno, svi izlazi povezani sa hashom ili acquisition_id. Dnevni export/manifest sa datumom generisanja, brojem redova i coverage. Ne miješati nezavisne izvore pod istim station_id bez dokumentovanog mapiranja.

Timestamp lokalnog izvora nema eksplicitan offset u testiranom JSON-u; koristiti Europe/Sarajevo kao označenu pretpostavku tek nakon provjere prikaza. DST dvosmislenosti i nepostojeće lokalno vrijeme flagovati, očuvati raw vrijednost i ne praviti lažan UTC. Dnevni timestamp 00:00 ne znači trenutno mjerenje u ponoć; granice prozora i stvarnu definiciju utvrditi od operatora. Nikada ne nadomjestiti propuštena mjerenja vremenom preuzimanja.

## DERIVED

Samo dokumentovani periodi i jedinice, reproducibilan filter, verzija pravila, lista ulaznih uzoraka ili izvještaj o pokrivenosti, bez prikrivenog imputiranja. Outlier označiti, ne briši. Za analizu vjetra provjeriti jedinice, smjer (od/ka), miran vjetar i prostornu reprezentativnost. Posebno odvojiti građanske senzore, referentne stanice, meteorološke izvore i emisije dimnjaka.
