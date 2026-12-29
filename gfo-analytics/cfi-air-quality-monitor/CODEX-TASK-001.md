# CODEX — CFI-AQM-DEPLOY-001

Status: READY FOR IMPLEMENTATION | cilj: namjenski drugi HP laptop koji je stalno uključen i ima internet | verzija zadatka: 0.1

## Mandat

Na drugom HP računaru kojem Codex već ima ovlašćen pristup implementiraj i instaliraj CFI Air Quality Monitor – Banja Luka, s prioritetom na neprekidnom preuzimanju javnog gradskog JSON-a. Ne izvršavaj zadatak na glavnoj CFI razvojnoj radnoj stanici, Academy demo VPS-u ili drugom postojećem serveru. Ne mijenjaj njihova okruženja, servise, repozitorije ili podatke.

## 0. Preflight i sigurnost

- Potvrdi identitet ciljnog računara putem postojećeg odobrenog pristupa, OS, CPU/RAM/disk, dostupno slobodno mjesto, mrežu, vrijeme/NTP i postojeće servise. Ako nije jasno koji je računar, STOP i pitaj vlasnika. Ne iznositi hostname, IP, korisnička imena i pristupne putanje u javni repo.
- Kloniraj ili ažuriraj javni repo vekisamara/gradjanska-forenzika u poseban radni direktorij, provjeri AGENTS.md ako postoji, README i sve dokumente u gfo-analytics/cfi-air-quality-monitor/. Sačuvaj sve nepovezane lokalne izmjene. Develop na zasebnoj grani dev/cfi-aqm-001 ili drugoj konvencionalnoj grani; nemoj force-push.
- Prije instalacije izmjeri resurse i odaberi niskorizičnu varijantu (Python + SQLite + scheduler). Koristi podržane verzije, službene repozitorije, minimalne zavisnosti i najmanja potrebna prava. Ne mijenjaj firewall, DNS, SSH, VPN, postojeći Docker/Tutor, globalnu konfiguraciju ili pristupne podatke. Ako su potrebna nova prava ili izmjene napajanja/sleep postavki, objasni i traži odobrenje umjesto samovoljne promjene.
- Odvoji projektni kod, persistent data directory, logove i tajne. Nema javnog web porta; eventualni lokalni dashboard bind 127.0.0.1. Sigurno zadrži verifikaciju TLS-a, ne zaobilazi blokade, ne stavljaj API ključeve u Git.

## 1. Provjera izvora

Preuzmi jedan HTTPS GET sa URL-a iz sources.json. Sačuvaj neizmijenjeni odgovor, vrijeme, status, veličinu, hash SHA-256 i provjeri root ok/stations. Potvrdi tačne nazive, tri perioda, 14 polja, moguće praznine, jedinice i semantiku vremenskih oznaka. Ako je shema promijenjena, arhiviraj odgovor, zaustavi normalizaciju i dokumentuj odstupanje. Ne zaustavljaj legitimno RAW prikupljanje zbog greške parsera.

Uporedi nekoliko vrijednosti sa gradskom stranicom; ne tvrdi da su podaci validirani od institucije. Provjeri robots/terms/licencu i pravila ponovne upotrebe, ne zaobilazi ograničenja. P0 nema masovno javno redistribuiranje podataka.

## 2. Implementacija

Kreiraj čitljiv Python paket u okviru ovog projektnog direktorija (src/ i tests/), konfiguraciju bez tajni, os-specific service/timer ili Task Scheduler definiciju, README za deployment i rollback. Standardna biblioteka gdje je izvodljivo. Implementiraj:

- collector one-shot bez interaktivnih pitanja, timeout oko 20–30 s, jedan zahtjev/ciklus, maksimalna veličina tijela, uz normalnu TLS verifikaciju i poštovanje Retry-After, bez retry oluje; zabilježi HTTP/neispravan JSON/timeout/nepoznatu shemu; nema agresivnih pokušaja;
- RAW content-addressed storage, SHA-256 provjera, atomsko pisanje bez prepisivanja, manifest i append-only događaji sa stabilnim ID-jem;
- SQLite s migracijom sheme, transakcije, jedinstveni ključevi za logički uzorak i reviziju te veze ka akviziciji; detaljna specifikacija DATA-CONTRACT-v0.1.md;
- normalizacija perioda i ćelija; nepoznato/prazno ostaje NULL, izvorna vrijednost ostaje dostupna; očuvaj korekcije i vremenske oznake; izbjegni dupliranje kod istih očitanja;
- CLI/status + CSV export s jasnim zaglavljima i periodima; osnovni dashboard/HTML ili CLI report za stanje, zadnja mjerenja, starost podataka i pokrivenost;
- testove sa sintetičkim fixtureom (ne koristi javni endpoint u unit testovima); test nevalidnog JSON-a, duplikata, izmjene uzorka, nedostajućih polja, nepoznatog rasporeda, UTC/DST, greške pisanja i integriteta;
- .gitignore ili globalno odvojene radne putanje za runtime podatke, SQLite, logove, tajne i izvještaje sa detaljima laptopa. Dnevni manifest, verifikator, backup instrukcije bez slanja na neodobrenu destinaciju.

## 3. Instalacija i puštanje u rad

Pokreni testove, zatim instaliraj samo ovaj projekat na provjereni HP računar. Scheduler svakih 5 minuta (jedan GET/ciklus), sprečavanje preklapanja, logovanje, automatski start nakon restarta. Ako server zahtijeva duži interval, primijeni ga i dokumentuj. Ako računar nije dostupan ili endpoint ne radi, jasno označi blokadu; ne simuliraj uspješnu akviziciju.

Pokreni stvarnu inicijalnu akviziciju i provjeri sljedeći planirani ciklus. Prikaz dvije akvizicije ne znači nužno dva različita meteorološka uzorka — provjeri oba nivoa. Potvrdi da su sva tri gradska mjesta prepoznata, RAW hashovi provjerljivi, baze i logovi trajni. Ne restartuj računar bez odobrenja; provjeri konfiguraciju autostarta i simuliraj restart samo projekta ako je bezbjedno.

## 4. Dodatni izvori / dashboard

P0 ne uslovljavati dodatnim API ključevima ili Grafanom. Nakon uspješne osnovne akvizicije provjeri OpenAQ Lazarevo, EEA i RHMZ, dokumentuj pristup, pokrivenost, kašnjenje i uslove korišćenja. Za API ključ koji nije dostupan traži vlasnika, ne kreiraj naloge na svoju ruku. Predloži i, ako resursi i postojeći softver dozvoljavaju bez konflikta, pripremi lokalnu vizuelizaciju (Grafana/PostgreSQL uz zasebne servise i read-only korisnika). Ostavi SQLite/RAW kanonskim P0 zapisom; ne migriraj niti briši originalne dokaze. Ne uključuj građanske senzore ili dimnjačke podatke bez potvrđene dostupnosti, kvaliteta i semantike.

## 5. Git i izvještaj

Sačuvaj kôd, testove, primjer konfiguracije, instalacione definicije i sanitizovani tehnički izvještaj u javnom repozitoriju na razvojnoj grani. Ne commituj stvarnu bazu, sirove arhive, tajne, podatke o računaru ili pristupu. Otvori PR prema main i pošalji link, ne spajaj ga bez odobrenja. Ne mijenjaj blog/ i ne objavljuj članke.

Izvještaj vlasniku: PASS/FAIL/NOT TESTED prema ACCEPTANCE-v0.1.md; potvrđen ciljni računar (detalji samo privatno); OS i resursi; lokalne putanje samo privatno; stanje schedulera, interval, vrijeme prvog i posljednjeg izvođenja u UTC i lokalno, broj uspješnih/neuspješnih akvizicija, broj stanica i normalizovanih perioda, broj praznina, hash provjera, način provjere statusa i rollback; git commit/PR, rezultati testova, blokade i sljedeći korak. Naknadna provjera nakon 24 h i 7 dana je plan, ne tvrdnja da je već izvršena.

Prioritet: početi stvarnu akviziciju bez odlaganja, ali ne na pogrešnom računaru i ne bez očuvanja dokaza.
