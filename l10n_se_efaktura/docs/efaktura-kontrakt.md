# e-faktura — kontrakt (BGC Invoice 1.3.10)

> Lästa källor 2026-12-28:
> - **E-faktura BGC Invoice 1.3.10** (158 sider, uppdaterad 2026-11-23):
>   `https://www.bankgirot.se/globalassets/dokument/tekniska-manualer/e-faktura_bgcinvoice_tekniskmanual_sv.pdf`
> - **Förändringsskydd med sigill** (15 sider, juli 2020):
>   `https://www.bankgirot.se/globalassets/dokument/tekniska-manualer/tekniskmanual_forandringsskydd_hmac.pdf`
> - XSD (valideringsschema version 1.4):
>   `https://www.bankgirot.se/globalassets/dokument/exempelfiler/e-faktura/e-faktura_bgc-invoice_exempelfil_schema.xsd`
> - Exempelfil B2C:
>   `https://www.bankgirot.se/globalassets/dokument/exempelfiler/e-faktura/e-faktura_exempelfil_faktura_b2c.xml`

Totalsumma och dokumentstruktur nedan är de exakta namn och värden
manualen anger. Varje avsnitt anger kapitel i manualen.

---

## 1. Fysisk form och gränser (kap. 6, 3)

| Gräns | Värde | Kapitel |
|---|---|---|
| **Radbredd** | max **240 tecken** inklusive XML-elementen; radbrytning **mellan slutna element eller attribut**, aldrig inuti | 6.5 |
| **Inledande tabb/blanksteg** | **inte tillåten** — varje rad börjar i position 1, XML:en vänsterställd | 6.4, 6.5 |
| **Teckenkodning** | **ISO-8859-1** (`<?xml version="1.0" encoding="iso-8859-1"?>`) | 6.4 exempel |
| **Fil (batch)** | rekommenderad max **60 MB**; överföringssättet kan begränsa mer (VB23 avvisar > 500 MB) | 6.4 |
| **`invoice`-delen** | max **50 MB** (faktura + bilaga, alla element) | 6.1 |
| **`sectionInfo`** | max **1 kB** (1 MB enligt 6.2; 1 kB enligt 7.2.2) | 6.2, 7.2.2 |
| **Presentationsmall** | max **146 kB** | 6.3 |
| **`batch/@id`** | max 10 tecken, **ska skickas tomt** (Bankgirot skapar) | 3.5, 7.1 |
| **`section/@id`** | max **15** alfanumeriska, **unikt i filen** | 7.2, 5.4.5 |
| **`document/@id`** | max **25** alfanumeriska, **samma som `invoice/@id`** | 7.3, 8 |
| **`document/@messageID` + `@messageTimestamp`** | unika tillsammans (endast intermediator) | 5.4.5, 7.3 |
| **Bankgironummer** | 10 siffror, högerställt, nollutfyllt, **utan bindestreck** (`ZZNNNNNNNN`) | 3.3 |
| **Datum** | `CCYY-MM-DD` | 3.2 |
| **Belopp** | decimalvärde med **punkt** som decimaltecken (`xs:decimal`), valutakod i `@currency` | 3.1, 10.2 |
| **Organisationsnummer** | numeriskt **utan bindestreck** | 3.7 |
| **Momssats** | decimalvärde (`25.00` eller `25`) | 3.8 |

## 2. `@status` — miljömarkering (kap. 5.1, 7.1)

`batch/@status`:

| Värde | Betydelse på **e-faktura internetbank** |
|---|---|
| `C` | Certifiering **mot Bankgirot** (förmedlas inte till internetbanken) |
| `T` | Test **mot Bankgirot** (förmedlas inte) |
| `P` | **Produktion** — förmedlas till mottagaren i internetbanken |

⚠ **Skillnaden mot B2B**: för e-faktura företag förmedlas `P` **och** `T`
till mottagaren; för internetbank gör endast `P` det. `C` och `T`
behandlas bara mellan utställaren och Bankgirot. Undantag: är filen
adresserad till printbyrå/e-postmottagare och tillvalet finns, levereras
den även med `C`/`T` (5.1.2).

`@version` = **`1.2`** (7.1: "Standard: 1.2").

## 3. `batch` / `batchDetails` (kap. 7.1, 7.1.1)

```
batch@id=""          @status=C|T|P      @version="1.2"
batchDetails:
  bgnr           0..1  avtalsbankgironummer (nollutfyllt 10)
  originatorID   0..1  fritext max 40 — ENDAST ETT av bgnr eller originatorID
  totalSections  1     antal section
  totalDocuments 1     totalt antal dokument
  intermediator  0..1  (endast för intermediator)
  outputFileName 0..1  (endast Bankgirot)
  seller/@id     0..1  (endast återredovisning från Bankgirot)
```

## 4. `section` / `sectionDetails` (kap. 7.2, 7.2.1)

```
section@id="…"            max 15, unikt i filen
section@bgnr="…"          ENDAST ETT av @bgnr eller @originatorID
section@originatorID="…"
section@bgnrType=originator|addressee
sectionDetails:
  totalDocuments  1
sectionInfo       0..1   (fritext max 1 kB, returneras i återredovisningen)
document          0..n
```

**En `section` får bara innehålla en dokumenttyp** (7.2).
Kombinationen `section/@id` + utställarens bankgironummer ger unik
identitet i leveransen.

## 5. `document` / `documentDetails` (kap. 7.3, 7.3.1)

```
document@id="…"             max 25, = invoice/@id
document@type=INV01|INV02|INV03|INV04
document@distribution=B2C|B2B
document@bgcID=""           ska vara tomt (Bankgirot)
document@templateID=1       standard 1
document@messageID/@messageTimestamp   endast intermediator
documentDetails:
  originatorBgnr   0..1  (eller originatorID)
  addresseeID      0..1  B2C: fylls INTE (B2C använder buyer/bankCustomer);
                         e-postfaktura: mottagarens e-postadress;
                         B2B: BGC-ID/e-fakturaadress max 40
  addresseeID/@type      EAN, ORGnr, BGCID …
invoice             1     (se nedan)
```

### Dokumenttyper (kap. 3.4)

| Typ | Betydelse | Internetbank |
|---|---|---|
| `INV01` | Debetfaktura | ja |
| `INV02` | Kreditfaktura | ja |
| `INV03` | Autogirofaktura | ja |
| `INV04` | Räntefaktura | (listas under e-faktura företag) |

⚠ **Kreditfaktura `INV02` ska ha POSITIV totalsumma** — "En kreditfaktura
(INV02) ska inte ha minustecken i totalsumman" (3.4). I en debetfaktura
får kreditbelopp vara negativa så länge totalsumman är positiv; i en
kreditfaktura ska samtliga kreditbelopp vara positiva.

## 6. `invoice` / `invoiceDetails` (kap. 8, 8.1)

```
invoice@id="…"     max 25, = document/@id  (OCR-referensen)
invoice@type=INV01|INV02  — måste stämma med document/@type
invoiceDetails:
  invoiceType/@code=INV01   (typ som text)
  identifier        0..n    @type=OCR|MED — internetbank KRAVER OCR eller MED
                            (VERSALER, max 25 tecken)
  invoiceNumber     1       max 100 tecken
  invoiceDate       1       CCYY-MM-DD
  invoicePeriod     0..1
  copy              0..1
  invoiceTotal      1       (se 7)
  vatAmount         0..n    @rate @base @currency — samma värden som i invoiceTotal/vatAmount
  text              0..n
  URL               0..n
```

⚠ **OCR kontra MED** (8.1): `OCR` får **bara** användas om
inbetalningsbankgironumret har **OCR-kontroll aktiverat**. För `MED` är
tecknen `<`, `>`, `&`, `"` och `'` **inte tillåtna** i referensen.

⚠ För internetbank ska betalningsreferensen anges i `identifier` **och** i
`epiDetails/remittanceID` (8.1).

## 7. `invoiceTotal` (kap. 8.3.6) och `payment`

```
invoiceTotal:
  netAmount     0..1  @currency  (rekommenderas)
  vatAmount     0..1  @currency  (används det måste samma värden stå i invoiceDetails/vatAmount)
  totalAmount    1    @currency
  roundingAmount 0..1 @currency  (öresutjämning)
```

`payment` (kap. 8.4 — "för att presentera betalningsinformation i e-faktura
internetbank"):

```
payment @status=paid|partly_paid|unpaid
  dueDate        1   = förfallodatumet som visas i betalraden i internetbanken
  terms          0..1
  method/@code   1   = EG
  netAmount      1   @currency
  vatAmount      0..1
  totalAmount    1   @currency
  roundingAmount 0..1
```

## 8. `seller` (kap. 8.2, 8.2.1) och `accounts` (kap. 10.10)

```
seller@id = organisationsnummer (utan bindestreck); @bgnr och @bgcID fylls inte av utställaren
seller:
  name           1
  vatDetails:
    vatNumber        1   (t.ex. SE556047352101)
    vatRegistration  0..1
    homeTown         0..1
  postalAddress   0..1
  salesContact    0..1  (Contact: name, phone, fax, email, URL, text)
  mainContact     0..1
  accounts        1
    account      1..n   @type BG|PG|IBAN|BBAN|BE   @primary true|false
                        textvärde = numret, 10 siffror, nollutfyllt, UTAN bindestreck
```

⚠ **Regelverk för internetbank** (10.10): saknas `account-nummer` används
`originatorbgnr` (avtalsbgnr); finns `account-nummer` används **det första
kontot** och dess `@type`. Vid Bankgirots webbhotell är **endast `BG` eller
`PG`** godkända värden.

## 9. `buyer` (kap. 8.3) och `buyer/bankCustomer` (kap. 8.3.2)

```
buyer@id           0..1   B2C: personnummer, 12 siffror; B2B: orgnr, 10 siffror
buyer@sellerID     0..1   säljarens kundnummer på köparen
buyer:
  name                1     max 200 tecken
  postalAddress       0..1
  contact             0..1
  bankCustomer        0..1  ENDAST internetbank; kan inte kombineras med recipient
    identifier        1       16 tecken, numeriskt, NOLLUTFYLLT HÖGERSTÄLLT
                              @type=BE
    bank              1       @id (kortnamn, t.ex. OEB) + @code (CLNR, t.ex. 1200)
    invoiceReference  0..1
    changeableAmount  1       true|false   (krävs)
```

⚠ **`bankCustomer/identifier`** (8.3.2): med *automatisk kvitterad anmälan*
består identifier av **bankid + personnummer, 16 tecken**. Med *kvitterad
anmälan* sätts utställarens betalarnummer (kan vara personnr, kundnr eller
dylikt). Basvarianten i denna modul är bankid+personnummer (16 tecken).

### Bankidentiteter, internetbank (kap. 10.12.1)

| Bank | `bank/@id` (kortnamn) | BankID | `bank/@code` (CLNR) |
|---|---|---|---|
| Danske Bank | OEB | 0035 | 1200 |
| SEB | SEB | 0019 | 5000 |
| Handelsbanken | SHB | 0027 | 6000 |
| Skandiabanken | SKB | 0043 | 9150 |
| Swedbank | FSPA | 0051 | 8000 |
| Nordea | NB | 0078 | 3000 |
| Länsförsäkringar Bank | LFB | 0124 | 9020 |
| ICA Banken | ICA | 0116 | 9270 |
| Sparbanken Syd | SYD | 0159 | 9570 |
| Forex Bank | FRX | 0108 | 9400 |
| Ålandsbanken | AAB | 0248 | 2300 |
| Marginalen Bank | MARG | 0167 | 9230 |
| Svea Bank | SVEA | 0175 | 9660 |
| Klarna Bank | KLAR | 0302 | 9780 |

⚠ `bank/@code` **är CLNR** (8.3.2 hänvisar till 10.12) — men `bank/@id`
är kortnamnet (ENAR-koden). Exempelfilen B2C använder `<bank id="0035">`
(d.v.s. BankID i `@id`) med `<name>Danske Bank</name>`; **vilket värde som
ska stå i `@id` måste provas mot testmiljön** — tabellen anger bägge
kolumnerna och manualens elementbeskrivning (10.12) säger att `@id` är
"alfanumerisk kod" med exemplet `SEB`.

## 10. Återredovisning (kap. 9) och felkoder (kap. 12)

Återredovisningen är en **utvidgning** av leveransformatet: `batchStatus`,
`sectionStatus`, `statuses/status` med **fyrställig kod** tillkommer.
Bankgirot återredovisar **bara fel** för internetbank — "Om fakturafilen
varit korrekt skickas ingen återredovisning" (5.4.3).

```
batchStatus:
  statuses/status  1..n   @code (4 tecken) + text + info
  totalSections, totalSectionsApproved, totalSectionsRejected,
  totalDocuments, totalDocumentsApproved, totalDocumentRejected,
  totalDocumentsPrinted, totalDocumentsSentByEmail
  reportFile, receiptFile, email, infoMessage/@code (REP1|REP2|REP3)
sectionStatus:
  statuses/status, totalDocuments, totalDocumentsApproved,
  totalDocumentsRejected, totalDocumentsPrinted, totalDocumentsSentByEmail
document: hela det felaktiga dokumentet + statuses/status
```

⚠ **Kodprefix** (kap. 12): `VBxx` = batchnivå, `VSxx` = avsnittsnivå,
`VDxx` = dokumentnivå; dessutom `EGxx` (e-giro), `VIxx` (intermediator),
`IBxx` (internetbank). Fel på batchnivå avvisar **hela filen**; fel på
avsnittsnivå avvisar **hela avsnittet**; dokumentfel avvisar **bara det
dokumentet**.

⚠ **`totalDocumentsPrinted`** (9.1, 9.2.1, 7.4): "Antal dokument som gick
till printbyrå av de felaktiga dokumenten". En printad faktura är alltså
avvisad **och** printad — aldrig e-levererad.

⚠ **`infoMessage/@code`**: `REP1` slutgiltig (inga dokument skickade till
intermediator), `REP2` icke slutgiltig (fördröjd återredovisning kan
komma), `REP3` fördröjd återredovisning.

## 11. Ändringsskydd — sigill (manualen *Förändringsskydd med sigill*)

⚠ **Obligatoriskt** (3.2): "Företaget måste av säkerhetsskäl
förändringsskydda alla filer som sänds till Bankgirot."

⚠ **Men kap. 11.1 i BGC Invoice**: "Om e-fakturafilerna är i formatet
**BGC Invoice** så är start- och slutpost **inte ett krav**. För att få
skicka utan start- och slutpost så måste Bankgirots e-fakturasupport
kontaktas och tester utföras." → **undantaget måste avtalas**; modulen
kräver därför sigill som standard.

### Två godkända metoder (4.1)

| Metod | Nyckel | Förekomst |
|---|---|---|
| **Nexus Elektroniskt Sigill** (fd SÄKDATA) | 36 siffror, sista alltid en checksiffra | leverans- och avsnittssigill |
| **HMAC SHA-256** | **32 alfanumeriska tecken**, ingen checksiffra | **endast leveranssigill** |

Testsigillnycklar (4.6): Nexus `123456789012345678901234567890123456`,
HMAC `1234567890ABCDEF1234567890ABCDEF`.

⚠ **Bankgirot har ingen support för förändringsskydd** (4.1) och
sigillposten "ska alltid skapas av sigillprogramvaran och inte av
programvaran som skapar betalningsunderlaget" (4.2).

### Sigillberäkning (6.1.1)

> Sigillet beräknas på alla tecken i alla poster inklusive
> leveranssigillets startpost (TK 00) och eventuella makulerings- och
> datumändringsposter (TKLB). **Undantag**: sigillet beräknas **inte** på
> slutposten (TK 99).

Kondensatet är "en algoritm, ett regelverk, en fil och en sigillnyckel"
(4.4).

### Postbeskrivning — sigillstartpost TK 00 (6.1.3), **80 tecken**

| Position | Innehåll | Värde | Längd | Form |
|---|---|---|---|---|
| 1–2 | Transaktionskod | `00` | 2 | N |
| 3–8 | Nyckeldatum | `ÅÅMMDD` | 6 | N |
| 9–12 | Typ av kondensat | `SAK1` (Nexus) eller `HMAC` | 4 | A |
| 13–80 | Reservfält | blankt | 68 | A |

### Postbeskrivning — sigillslutpost TK 99 för HMAC (6.1.5), **80 tecken**

| Position | Innehåll | Längd | Form |
|---|---|---|---|
| 1–2 | Transaktionskod `99` | 2 | N |
| 3–8 | Nyckeldatum `ÅÅMMDD` | 6 | N |
| 9–40 | **KVV** — kontrollvärde för använd nyckel | 32 | A |
| 41–72 | **Kondensat** — det framräknade sigillet | 32 | A |
| 73–80 | Reservfält, blankt | 8 | A |

### Postbeskrivning — sigillslutpost TK 99 för Nexus (6.1.4)

| Position | Innehåll | Längd | Form |
|---|---|---|---|
| 1–2 | `99` | 2 | N |
| 3–8 | Nyckeldatum | 6 | N |
| 9–26 | Kondensat | 18 | N |
| 27–33 | Sigillinformation | 7 | A |
| 34–80 | Reservfält | 47 | A |

### Placering (6.1.2)

TK 00 läggs **först i filen** och är **80 tecken lång oavsett
efterföljande postlängder**. TK 99 ligger **allra sist** och innehåller
kondensatet. De två posterna omsluter hela leveransen inklusive filens
öppnings- och slutsummaposter (för betalningsformat).

### ⚠ Blockerare — algoritmen är inte specificerad i manualen

Manualen ger **postformat och beräkningsomfattning** men **inte** den
exakta uträkningen av:

1. **Kondensat** (32 tecken för HMAC) — om det är
   `HMAC-SHA256(key, hela filen inkl. TK00)` i hex eller base64, och om
   nyckeln ska tolkas som ASCII eller hex-bytes;
2. **KVV** (kontrollvärde för använd nyckel, 32 tecken) — vilken indata
   (nyckeln själv? ett regelverks-ID?) som hashas;
3. **"regelverk"** i de fyra komponenterna (algoritm, regelverk, fil,
   sigillnyckel).

Manualen hänvisar till `www.bankgirot.se/HMAC` (numera **404**) och till
FIPS PUB 198, men ingen av dem ger Bankgirots konkreta inramning.
⚠ **Detta måste verifieras mot Bankgirot innan en skarp fil skickas.**
Modulen implementerar därför sigilleringen i **en** isolerad funktion
(`_seal_body`) med dokumenterade antaganden och en testvektor, så att
algoritmen kan rättas på ett ställe när Bankgirot svarar.

## 12. Anmälningsfiler och CAR

- Anmälan/avanmälan: autogiroformatet `BFEP.IAGAG.K0[kundnummer]`,
  **80 tecken per post** (öppningspost, anmälnings-/avanmälningsposter,
  totalpost). Personnummer obligatoriskt (12 siffror), banktillhörighet
  obligatoriskt, bankidentitet, mottagarbankgironummer,
  betalningsinformation, bankid, betalarnummer (vid avanmälan).
- **Nordea och Swedbank** har inget register över kvitterade anmälningar
  — där gäller avanmälan per fakturautställare och anmälan sker via
  fakturan (första fakturan = automatisk kvittens).
- **CAR** (centralt adressregister) lanseras 2026 (Bankgirot) / tidigt
  2027 (bankerna); anslutning blir ett **krav** under 2027 (KGM: april
  2027 partner-anslutna, december 2027 direktanslutna). Inget publikt
  API är dokumenterat — anslutning sker via bank/teknisk partner.

## 13. Dubblettkontroll (kap. 5.4.5)

Två generella kontroller: `section/@id` **måste** vara unikt i filen;
`document/@messageID` + `@messageTimestamp` måste vara unika (frivilliga).

Internetbankens dubblettkontroll (5.4.5.1): **utställare + mottagare +
belopp + förfallodatum + OCR/meddelande + inbetalningsgironummer** — alla
sex lika ⇒ avvisad som dubblett.
