# CFI-AQM-DEPLOY-001 — kriterijumi prihvatanja

Svaki kriterijum: PASS / FAIL / NOT TESTED, sa dokazom ili razlogom. P0 je funkcionalan tek nakon potvrđenog stvarnog prikupljanja i schedulera na odobrenom HP računaru.

| ID | Uslov |
|---|---|
| A01 | Identitet ciljnog računara potvrđen privatno; postojeći servisi i drugi računari netaknuti. |
| A02 | Jedan stvarni HTTPS GET gradskog endpointa uspješan, izvor provjeren, 3 gradske stanice i periodi potvrđeni ili odstupanje dokumentovano. |
| A03 | Originalni bajtovi i SHA-256 provjerljivi; metapodaci i pokušaji sa UTC vremenom trajno sačuvani. |
| A04 | Unit testovi sa sintetičkim podacima: tri perioda, tačan raspored, Cyrillic, NULL i zero, nepoznata stanica/polje i shema, duplikat i korekcija, greške HTTP/JSON/IO, vremenske oznake i DST, bez stvarnih mrežnih zahtjeva. |
| A05 | Deduplikacija ne gubi akvizicije; korekcije očuvane, normalizovani zapisi povezani sa RAW hashom; test reproducibilnosti. |
| A06 | Scheduler aktivan, autostart konfigurisan, interval 5 min ili duži uz obrazloženje; nema preklapanja i retry oluje. |
| A07 | Najmanje dva odvojena stvarna ciklusa (jedan planirani), sa pregledom svježine mjerenja i broja stvarnih uzoraka. Bez lažnog backfilla. |
| A08 | Status/error log, starost po stanici i periodu, izvoz i manifest; hash verifikator PASS; upozorenje na zastarjele podatke i popunjenost diska. |
| A09 | Nema javnih portova, nema tajni/runtime podataka u Git-u, nema izmjena poslovnih/Academy/Tutor servisa; rollback instrukcija specifična za projekat. |
| A10 | Sanitizovani kôd/testovi/dokumenti u razvojnoj grani + PR; vlasniku privatni deployment izvještaj i komande za status. |
| A11 | Naknadna 24h/7d provjera: stvarna pokrivenost, vrijeme prekida/svježina, broj uspješnih/neuspješnih pokušaja, provjera manifesta; označiti NOT TESTED dok nije stvarno protekao period. |
| A12 | Lazarevo/OpenAQ/EEA, građanski senzori i budući dimnjački feed: status dostupnosti/licence/validacije; nisu P0 uslov, ne predstavljati ih kao aktivne ako nisu testirani. |

Rollback: zaustaviti i deaktivirati samo CFI-AQM scheduler/servis, zadržati RAW arhivu, bazu i manifest, bez brisanja podataka. Potvrditi da su ostali servisi netaknuti. Mogući restart računara, mrežne promjene i dodatna infrastruktura zahtijevaju zasebno odobrenje ako nisu pokriveni ovim zadatkom.
