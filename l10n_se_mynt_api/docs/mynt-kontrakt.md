# Mynt Partner API — kontraktet modulen bygger på

Verifierat mot <https://docs.mynt.com> 2026-12-28 (sidorna *Get started with
Mynt Platform*, *Onboarding overview*, *Card transactions*, *P2P
transactions*, *Top-up*, *Light/Native/White Label integration*) och mot
*Light integration* 2026-12-29. Det här är fälten, värdarna och grindarna
koden får förlita sig på. Ändrar Mynt något ska den här filen uppdateras
först.

## Light — ansvarsfördelningen (verifierat 2026-12-29)

Light är **standardnivån**. Mynt äger inloggning, kort och kortens liv:

| Steg | Ägare |
|---|---|
| Bolaget uttrycker intresse i vår yta | vi |
| ``POST /v1/companies`` | vi |
| ``POST /v1/people`` med roll | vi |
| Utlöser e-postinbjudan till varje användare | vi |
| Användaren registrerar sig och loggar in | **Mynt** (webb + app) |
| KYC, kredit, kortbeställning, aktivering | **Mynt** |
| SCA, PIN, 3DS-godkännande, tokenisering | **Mynt** |
| Transaktioner → webhook → bokföring | vi |

- **Inbjudan** är en egen åtgärd och kan köras **flera gånger** (”It can be
triggered multiple times if needed”). Samma ``externalId``, ingen ny person.
- **Mynt blockerar** att användare läggs till i Mynts webb — användarlistan
  ska komma från partnern via API.
- **Minst en ADMIN** vid företagets första uppsättning: den första ADMIN får
  aktiveringsguiden i Mynts webb (KYC, pengar/kredit, beställ kort) och blir
  kontaktperson för företagsnotifieringar. Kontaktperson byts via Mynts
  support.
- **Tokenisering** (Apple Pay/Google Pay) kräver korrekt telefonnummer på
  personen — på Light är det Mynts person, inte vår.
- **3DS**-köp godkänns i Mynts app.

### Rollerna

| Roll | Rättigheter |
|---|---|
| ``CARD_HOLDER`` | Har kort, handlar upp till en gräns; ser **bara egna** transaktioner |
| ``ACCOUNTANT`` | Ser **alla** transaktioner; kan **inte** konfigurera användare, beställa kort eller ha kort |
| ``ADMIN`` | Allt: konfigurerar användare, beställer kort, ser alla transaktioner, kan ha kort |
| ``NONE`` | Sätts bara av Mynts support, aldrig via API |

### Native-funktioner som INTE får anropas på Light

Kortbeställning, kortaktivering och visning av känslig kortdata (PAN/CVV/
PIN). De avvisas lokalt före nätverksanrop.

## White Label — Mynts app i vårt varumärke (verifierat 2026-12-29)

Källor: `docs.mynt.com/white-label-integration`, `docs.mynt.com/web-mobile`,
`docs.mynt.com/option-overview`, `docs.mynt.com/strong-customer-authentication`.
Verifierat mot asset-paketet `white-label-assets.zip` (hämtat 2026-12-29).

> "native mobile and web applications, all under your brand" —
> "you choose the modules, features, and integrations"

### Domän

1. Lägg en **CNAME-post** i din DNS.
2. Peka den mot domänen din **Mynt-tekniska kontakt** ger dig.
3. **Bekräfta konfigurationen med Mynt.**

### Assets — format och mått

| Asset | Format | Mått |
|---|---|---|
| Logo | SVG (föredraget) | 130 × 40 px |
| Favicon | ICO | 32 × 32 px |
| Login page image | WEBP | 720 × 1024 px |
| Overview image | WEBP | 900 × 250 px |
| Physical card | SVG | 234 × 141 px |

⚠️ **Två avvikelser i Mynts eget paket** (kontrollerat 2026-12-29):
`favicon-32x32.svg` (guiden säger ICO) och kortbilden `235 × 140`
(guiden säger 234 × 141). Guiden är kontraktet; paketet är exempel.

### Färgpalett (Mynts standardvärden)

| Område | Default |
|---|---|
| Primary color | `#2A73FF` |
| Secondary color | `#000000` |
| Main background | `#F8F8F7` |
| Menu background | `#F8F8F7` |
| Virtual card color | `#2A73FF` |
| Primary text color | `#1C1B1F` |
| Secondary text color | `#68676A` |

### Knappar och typsnitt

| Attribut | Default |
|---|---|
| Button corner radius | 8 px (slider) |
| Primary font | `Mynt Sans Display` |
| Secondary font | `Inter` |

### SCA och 3DS

> "Mynt offers a fully integrated white-label app for card management,
> which includes full SCA functionality."

> "partners can rely on Mynt's infrastructure to manage SCA and 3DS
> authentication. It can be used either as a permanent solution or as an
> interim step…"

**På White Label bygger vi inget eget SCA-flöde, ingen egen 3DS-webhook och
ingen egen callback.**

### Öppna frågor (påstås inte)

| Fråga | Status |
|---|---|
| W-q1 — vem beställer/aktiverar kort? | **Ej dokumenterat.** Option-overview säger att användare hanterar kort och utgifter i Mynts anpassningsbara webb/mobil; kortbeställning/aktivering är inte bekräftad |
| W-q2 — 3DS/SCA-ansvaret | **Besvarad** (se ovan) |
| W-q3 — vilka API:er/mottagning? | **Ej dokumenterat** |
| W-q4 — partnertariff för White Label? | **Ej publicerat** |
| W-q5 — modulkatalogen och hur valet skickas? | **Ej dokumenterat** |

## Miljöer

| Miljö | API-rot | Webapp |
|---|---|---|
| Produktion | `https://partner-api.mynt.se` | `https://app.mynt.com` |
| Utveckling | `https://partner-api.dev.mynt.se` | `https://app.dev.mynt.com` |

- Header `partner-api-token: <token>`. Tokens är **miljöspecifika** och ges av
  Mynt vid avtalsstart.
- Endast JSON in/ut (`application/json`).
- Produktion kräver **IP-allowlist** — våra utgående IP:er lämnas till Mynt
  innan produktionssättning.
- Utvecklingsmiljön **skickar riktiga SMS/e-post** och skapar slumpmässiga
  testtransaktioner (påverkar inte saldot). Använd bara adresser vi
  kontrollerar.

### ⚠️ Två värdnamn i dokumentationen (Q1)

| Sida | Värd |
|---|---|
| *Get started* (API-rot) | `partner-api.mynt.se` / `partner-api.dev.mynt.se` |
| *Onboarding overview* | `https://api.mynt.com/v1/companies/generate-onboarding-url` |
| Resultatet av onboarding-anropet | `https://onboarding.mynt.com/company/<companyId>` |

Båda står i Mynts egen dokumentation. Modulen använder **`partner-api.*` som
bas för alla anrop** (det är den dokumenterade API-roten) och har
`onboarding_base_url` som **eget fält** på anslutningen, så värdet kan
ändras utan kodändring när Mynt bekräftar vilket som gäller.
**Q1 är alltså inte löst** — den är gjord konfigurerbar i stället.

## Idempotens — `externalId`

Alla skapande anrop tar ett `externalId` som **klienten genererar före
anropet** och sparar på den lokala resursen:

| Status | Betydelse | Klienten |
|---|---|---|
| `201 Created` | resursen skapades | lyckat, spara Mynt-id |
| `200 OK` | resursen fanns redan (retry) | lyckat, spara Mynt-id |
| `409 Conflict` | samma `externalId`, andra egenskaper | **stopp** — inget nytt id genereras |

## Versioner

Nya fält och nya optionella parametrar kan tillkomma **utan versionsbump**.
Klienten ignorerar okända fält och förutsätter aldrig fältordning.

## Resurser

| Resurs | Nyckel | Notering |
|---|---|---|
| **Company** | `businessId` + `externalId` | **en** company per partner; `companyId` är Mynts id |
| **Person** | `externalId` | roller: `ADMIN`, `CARD_HOLDER`, `ACCOUNTANT`, `NONE` |
| **Card** | `cardId` | `cardType` `virtual` / `physical` |
| **Account** | — | bolagets konto |
| **Transaction** | `id` | se nedan |

Minst **en ADMIN** per företag krävs; den första ADMIN blir kontaktperson för
företagsnotifieringar. Mynt **blockerar** att lägga till användare i webben —
användare ska skapas via API.

## Onboarding

```
GET  <api-rot>/v1/companies/generate-onboarding-url   -> länk
POST https://onboarding.mynt.com/company/<companyId>   {"people": [{externalId, name}]}
```

Webhooken tillbaka:

```json
{"event": "card_assignment_requested", "companyId": "cmp_12345abcde",
 "timestamp": "2023-09-15T14:22:33Z",
 "data": {"people": [{"externalId": "123", "name": "Example Name", "cardType": "virtual"}]}}
```

⚠️ **Inget skapas automatiskt** av webhooken: den säger bara vilka personer
som ska ha kort. Personer och kort skapas av oss via standard-API:t med
samma `externalId`.

## Transaktionswebhooken

Mynt `POST`ar till **vår** URL: `POST <partner-URL>/…/transaction/{id}`.
Fullständig URL, headernamn och token lämnas till Mynt vid integrationen —
**vi väljer headernamnet** (modulen använder `partner-api-token`, samma namn
som API:et).

| Krav | Värde |
|---|---|
| Svar | `200`, `201` eller `204` vid lyckad mottagning |
| Idempotent | flera identiska anrop ska ge samma resultat |
| `RESERVED` efter `SETTLED` | ska tålas — reservationen kan kastas |
| Retry | växande fördröjning, **upp till 4 dagar** |
| Statusar | `RESERVED`, `SETTLED`, `CANCELLED`, `REJECTED` |
| Revidering | samma `id` kan komma med **ny `rev`** även efter `SETTLED` |

### Fälten (verifierade mot `docs.mynt.com/card-transactions`)

| Fält | Typ | Betydelse |
|---|---|---|
| `id` | uuid | transaktionens id |
| `rev` | int | revision, högre = nyare |
| `status` | str | `RESERVED`/`SETTLED`/`CANCELLED`/`REJECTED` |
| `companyId` | uuid | Mynts bolagsid |
| `companyExternalId` | str | vårt `externalId` |
| `personId` | uuid | Mynts personid |
| `personExternalId` | str | vårt `externalId` |
| `cardId` | uuid | kortets id |
| `lastFourDigits` | str | sista fyra |
| `date` | datetime | terminalens tidszon |
| `settlementDate` | date/null | svensk tidszon |
| `totalAmount` | `{value, currency}` | **tecken relativt kontot** — negativt när pengar lämnar kontot |
| `originalAmount` | `{value, currency}`/null | originalvaluta |
| `name` | str | merchant |
| `city`, `country` | str | plats |
| `mcc` | str | merchant category code |
| `responseCode`, `responseCodeDescription` | str | svarskod |
| `fileHandles` | str[] | kvitton |
| `sourceInvoiceId` | str/null | koppling till faktura |

`description` (visas för användaren) finns på sidan men inte i exemplen.

### `REJECTED`

Ska **inte bokföras** — men sparas för support.

## Kreditfakturor och topup-kvitton

Skickas som webhooks med **referens till PDF**. Externa fakturor (White
Label-portalen) har `date`, `description`, `amount`, `invoice` (PDF).

## Top-up

`getDepositInfo` returnerar `null` tills KYC är godkänd — **till dess får
inga påfyllningsuppgifter visas**. Metoder: Bankgiro (SE), SEPA (EUR), FIK
(DK), KID (NO).

## KYC och kredit

Status: `NOT_STARTED`, `PENDING`, `APPROVED`. Produkt/kredit:
`ENABLED`/`DISABLED`. Status kommer **bara från Mynt** — sätts aldrig lokalt.

## P2P

Enheten i en P2P-transaktion är ISO 20022:s **externa kodlista**. Exempel
från dokumentationen: `KILO`, `PIEC`, `METR`, `LITR`, `HOUR`, `KMET`,
`TONS`, `GRAM`, `SQMI`. Endpoint-sökvägen står inte i den extraherade
sidtexten — modulens klient använder den centralt definierade sökvägen
(`/v1/p2p`) och enheten valideras mot listan **före** anropet.

## Priser (D11) — källa och datum

**Slutkundens listpris** (mynt.com/foretagskort/priser, hämtad 2026-12-23):

| Post | Belopp |
|---|---|
| Essential | 0 kr/mån (upp till 5 användare) |
| Premium | 49 kr/mån per användare |
| Enterprise | Custom |
| Ersättningskort | 150 kr/kort |
| Inaktivt kort (12 mån) | 49 kr/mån |
| Bankomatuttag | 40 kr/uttag |
| Valutapåslag | 2,45 % |
| Kreditfaktura (per bolag/mån) | 89 kr (autogiro 0 kr) |
| Delbetalningsränta | 1,95 %/mån |
| Kreditlimit | 25 000 / 1 000 000 / 25 000 000 kr per nivå |
| Räntefria dagar | upp till 40 |

**Partnerns pris för Partner API / Native / White Label är INTE publicerat.**
Det ska begäras in och dokumenteras med källa — aldrig härledas ur
listpriset. (Task 0.4: begäran är inte skickad; punkten är öppen hos Mynt.)

## Personmodellen (Q2, task 0.3) — beslut

Mynts `Person` speglas på **`res.partner`**, inte `hr.employee`.

| Skäl | Följd |
|---|---|
| Kortinnehavare är inte alltid anställda (konsulter, delägare, praktikanter) | `hr.employee` hade tvingat fram anställningsavtal för en kortinnehavare |
| `l10n_se_mynt_api` ska inte bero på `hr` | `depends` är `l10n_se_mynt`, `account_journal_card_type` — ingen HR-beroende |
| Befintliga fält räcker | `mynt_person_id`, `mynt_external_id`, `mynt_role` på `res.partner` |
| Samma partner kan vara bolagets kontakt | Ingen kopia mellan `hr.employee` och `res.partner` |

Fälten sätts på den `res.partner` som bär kortet. En `hr.employee` som har en
`work_contact_id` använder sin partners fält; någon egen spegling görs inte.
