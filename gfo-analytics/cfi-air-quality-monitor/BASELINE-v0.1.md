# CFI-AQM — Baseline v0.1

Datum: 29.12.2026. | Status: prototip / početna specifikacija | Vlasnik metodologije: Građanska forenzika / CFI

## 1. Cilj

Uspostaviti trajnu, nezavisno arhiviranu i provjerljivu vremensku seriju javno objavljenih podataka o ambijentalnom vazduhu. Prva studija: prostorna i vremenska povezanost koncentracija zagađujućih materija u Banjoj Luci sa radom sistema grijanja, vremenskim uslovima i drugim izvorima emisija. Ne prejudicirati eventualnu odgovornost bilo kojeg proizvođača.

Dana 29.12.2026. objavljena je informacija da Eko toplane planiraju nabavku opreme za kontinuirano mjerenje čvrstih čestica na izvoru. Nabavka, puštanje u rad, javna dostupnost i kvalitet rezultata nisu potvrđeni. Prikupljanje ambijentalnih podataka treba početi čim je tehnički izvedivo, bez čekanja na tu opremu.

## 2. Izvori i faze

**P0 (prioritet odmah):** gradski JSON endpoint, provjeren 29.12.2026. bez autentifikacije. Tri stanice (Borik, Centar, Paprikovac), tri perioda (trenutni, prethodni sat, prethodni dan). Gradska stranica poziva endpoint svakih pet minuta; početi istim intervalom ili sporije ako server zahtijeva. Jedan zahtjev za sve tri stanice, ne pojedinačni zahtjevi po stanici.

**P1:** Republička stanica Lazarevo; OpenAQ (ID 6482140, EEA kao provider), RHMZ RS i EEA. Provjeriti licence, autentifikaciju, dostupnost, datume zadnjih mjerenja, podatkovnu pokrivenost i shemu prije uključivanja. Ne prikazivati zastarjele vrijednosti kao trenutne. RHMZ dnevni/mjesečni/godišnji izvještaji kao arhivski i validacioni sloj.

**P2:** nezavisni građanski senzori, uključujući Save Kovačevića, uz odvojenu kategoriju kvaliteta i procjenu kalibracije; podaci buduće kontinuirane emisijske opreme Eko toplana tek nakon provjere javnog pristupa i značenja polja. Registar izvora je u sources.json.

## 3. Prostorna osnova

Koordinate mjernih stanica prema javnim dokumentima RHMZ-a; Borik na lokaciji Vodovoda. Kompleks Eko toplana prema OSM/Mapcarta: približan centar 44.76815, 17.21516. Borik: 44.770505, 17.215249. Udaljenost vazdušnom linijom oko 262 m (nije udaljenost od dimnjaka), približan smjer od kompleksa ka stanici sjever. Ostale stanice su referentne lokacije za poređenje, ne automatski kontrolne tačke. Geometriju potvrditi preciznim koordinatama izvora emisija, visinom dimnjaka i metapodacima stanica.

## 4. Minimalna arhitektura

- Namjenski, stalno uključen računar, bez izlaganja servisa javnom internetu.
- Python 3, izolovano okruženje, SQLite kao operativna baza v0.1 (mali resursi, lokalni rad); prenosiv CSV/JSONL izvoz. Ako već postoji odgovarajući PostgreSQL/Grafana stack bez konflikta, koristiti odvojeni projektni servis; inače PostgreSQL i Grafana odgoditi dok osnovna akvizicija ne prođe testove. Ne uvoditi kompleksnu infrastrukturu radi same infrastrukture.
- Jedan planirani posao svakih pet minuta, bez preklapanja. OS scheduler: systemd timer na Linuxu; Task Scheduler na Windowsu uz odgovarajuću izolaciju. Nakon restarta nastaviti bez izmišljanja propuštenih mjerenja. UTC za akviziciju; izvorni timestamp i Europe/Sarajevo kao radna pretpostavka za lokalna vremena, uz potvrdu semantike i DST.
- RAW arhiva izvan Git-a: neizmijenjeni bajtovi HTTP odgovora, SHA-256, metapodaci, evidencija svakog pokušaja (uključujući iste sadržaje i greške). Deduplicirani blobovi su dopušteni, ali ne gubiti evidenciju pokušaja.
- NORMALIZED: podaci po stanici i periodu, verzija parsera, veza sa RAW zapisom. Bez tihog prepisivanja korekcija izvora, imputacije i konverzije nepoznatih jedinica.
- DERIVED: poređenja stanica, perioda, pojava i vremenskih uslova; verzija pravila, broj validnih opažanja, oznake praznina i nesigurnosti.
- INTERPRETED: ljudski pregled, tvrdnja–izvor–status, ograničenja, eventualna dodatna mjerenja i pitanja institucijama. Nema automatskog objavljivanja članaka.
- Lokalni pregled stanja: zadnje uspješno preuzimanje i starost svakog mjerenja, PM2.5/PM10 po stanici, smjer/brzina vjetra, pokrivenost, greške i praznine. Minimalni CSV/HTML/CLI pregled je dovoljan za P0; Grafana u P1 ako resursi to dopuštaju.
- Dnevni verifikacioni manifest, provjera hashova i periodičan backup u zasebnu privatnu lokaciju koju vlasnik odobri. Hash dokazuje integritet sačuvanih bajtova, ne autentičnost ili tačnost izvora sam po sebi. Sirova mjerenja ne slati AI servisima, niti u javni repo.

## 5. Hipoteze i metod

H1: razlika Borik–ostale stanice može zavisiti od pravca vjetra i rada izvora. H2: sezona, temperatura, inverzija, vlaga, padavine, saobraćaj, kućna ložišta i drugi izvori mogu objasniti značajan dio promjene. H3: eventualni podaci sa dimnjaka mogu omogućiti vremensko poređenje emisija i imisija, ali ne jednostavno dokazivanje uzročnosti.

Meteorološki smjer je u pravilu smjer OD kojeg vjetar duva (provjeriti dokumentaciju). Za Borik, vjetar iz južnog sektora bi okvirno mogao prenijeti masu iz smjera kompleksa; sektore odrediti nakon precizne geometrije i validacije smjera. Miran vjetar i nepoznati smjer označiti zasebno. Blizina stanice nije dokaz doprinosa izvora; uzeti u obzir visinu, disperziju i vrijeme transporta.

Uporediti iste vremenske prozore (ne miješati trenutno, satno i dnevno), izračunati pokrivenost i analizirati nedostajuće vrijednosti. Prije/poslije instalacije opreme ne znači prije/poslije smanjenja emisija; potrebno je kontrolisati sezonske i druge faktore. Ne izjednačavati indeks kvaliteta sa pravnim graničnim vrijednostima. Ne porediti mg/Nm³ na dimnjaku sa µg/m³ ambijentalnog vazduha bez odgovarajućeg modela i podataka. Za javni zaključak o pripisivanju izvora zahtijevati stručnu provjeru.

## 6. Operativni redoslijed

P0: provjera izvora, izrada i test kolektora, instalacija schedulera, odmah početak akvizicije, potvrda najmanje dva različita ciklusa, izvještaj. P1: provjera trajnosti i pokrivenosti nakon 24 h, nakon 7 dana, potom dodatni izvori i vizuelizacija. P2: plan analize, dokumentacija o emisijama, tek onda pilot analitički izlaz. Vlasnik potvrđuje prelazak u sljedeću fazu. Nijedan razvojni rezultat sam po sebi nije potvrda naučne hipoteze.
