# Kivra Tenant API — kontraktet modulen bygger på

Verifierat mot <https://developer.kivra.com> 2026-12-25 (Tenant API-referensen
och sidorna *Request limits*, *Duplicate control*, *Content*). Det här är
fälten och grindarna koden får förlita sig på. Ändrar Kivra något ska den
här filen uppdateras först.

## Miljöer

| Miljö | Bas-URL |
|---|---|
| Sandbox | `https://sender.sandbox-api.kivra.com` |
| Produktion | `https://sender.api.kivra.com` |

Helt skilda credentials, tenants och mottagare. `tenantKey` är hexadecimal
och går in i pathen: `/v2/tenant/{tenantKey}/…`.

## Autentisering — `POST /v1/auth`

`Content-Type: application/x-www-form-urlencoded`  
`Authorization: Basic base64(client_id:client_secret)`  
Body: `grant_type=client_credentials`

Svar 200:

| Fält | Typ | Betydelse |
|---|---|---|
| `access_token` | string | token att skicka som `Authorization: Bearer …` |
| `token_type` | string | typen |
| `expires_in` | integer | livstid i **sekunder** (Kivra: 8 timmar = 28800) |

400 = body ogiltig. 401 = client-credentials ogiltiga. Scopen styr vilka
tenants token får användas mot — en ny tenant kräver ny token.

## Mottagarmatchning

| Endpoint | Metod | Body | Svar |
|---|---|---|---|
| `/v2/tenant/{tenantKey}/usermatch/verified_email` | POST | `{"list": ["a@b.se", …]}` | `{"list": [...]}` — filtrerad, bara matchade |
| `/v2/tenant/{tenantKey}/usermatch/ssn` | POST | `{"list": ["191212121212", …]}` | `{"list": [...]}` |
| `/v2/tenant/{tenantKey}/companymatch/vatnr` | POST | `{"list": ["SE556840226601", …]}` | `{"list": [...]}` |

`ssn`-format: **`YYYYMMDDnnnn`** — 12 siffror, **utan** bindestreck.
Bortvalda (opt-out) exkluderas ur svaret. Matchningen är alltså svaret på
"finns användaren i Kivra och vill ta emot?" — den som inte finns i svaret
ska inte skickas till.

## Innehåll — `POST /v2/tenant/{tenantKey}/content`

Exakt **en** av `ssn`, `email` eller `vat_number`. `subject` (kort, 30–35
tecken), `type`, `parts[]` (base64) och för betalbara typer
`payment_multiple_options`.

### Typer

`accounting.invoice`, `accounting.invoicecreditnote`, `accounting.invoicereminder`,
`booking`, `invite.gift`, `invite.kyc`, `invite.research`, `invite.sign`,
`invite.voucher`, `invoice`, `invoice.debtcampaign`, `invoice.debtcollection`,
`invoice.donation`, `invoice.paymentnotice`, `invoice.reminder`,
`invoice.renewal`, `letter`, `letter.creditnotice`, `letter.form`,
`letter.salary`, `letter.signed`, `registered.letter`, `salaryslip`,
`ticket.event`.

### `invoice` (vår typ)

`payment_multiple_options` krävs — ett objekt:

| Fält | Krav | Betydelse |
|---|---|---|
| `payable` | **required** | `true` → fakturan kan betalas via Kivra; `true` kräver positivt belopp |
| `method` | **required** | `1` / `bankgiro` / `bg` (bankgiro) eller `2` / `plusgiro` / `pg` (plusgiro) |
| `account` | **required** | kontonumret |
| `currency` | **required** | **endast `SEK`** |
| `swish_alias` | valfri | Swish-alias; värdet **`disable`** stänger av Swish för fakturan |
| `autogiro_destination` | valfri | `disable` stänger av Autopay |
| `options[]` | **required** | `due_date` (ISO-datum, **ska ligga i framtiden** för `invoice`), `amount` (sträng, positivt om `payable`), `type` (`SE_OCR` eller `TENANT_REF`), `reference` (**max 25 tecken**) |

`parts[]`: `name`, `data` (base64), `content_type` (`application/pdf`),
valfri `responsive_part` (`text/html`).

### `retain` / `retention_time`

`retain` (boolean) och `retention_time` (`"30"` | `"390"`) får **bara**
användas för `letter.creditnotice`, `letter.salary`, `letter.signed`,
`salaryslip` och `invite.sign`. För en `invoice` svarar Kivra **422**. En
faktura till en icke-Kivra-användare kan alltså inte "hållas" — den måste
matchas före utskick.

### Svar 201

| Header | Betydelse |
|---|---|
| `kivra-objkey` | object key, hexadecimalt — **sparas på leveransen** |
| `kivra-retained` | boolean; bara med när innehållet hålls |
| `location` | URL till objektet |

## Gränser

| Gräns | Värde | Källa |
|---|---|---|
| Ett innehålls (hela JSON-objektet) storlek | **< 1 MB** inklusive inbäddade filer | *Request limits* |
| Med `responsive_part` | 2 MB | *Request limits* |
| Övriga endpoints payload | 10 MB, annars **HTTP 413** | *Request limits* |
| Per mottagare | **50 innehåll per minut** | *Request limits* |

## Duplicate control

I **produktion** levereras bara den **första** begäran när hela payloaden
upprepas byte-identiskt; senare identiska ger OK utan ny leverans. I
**sandbox är duplicate control avstängd**.

En omgenererad PDF (minsta binärdifferens) räknas som **ny leverans**.
Därför sparar modulen den exakta JSON som skickades innan anropet och
skickar samma bytes vid omförsök (design D7).

## Fel

| Del | Betydelse |
|---|---|
| 5-siffrig felkod i body | `code` |
| `x-error-code` | samma kod som header |
| `short_message` / `long_message` | kort och lång text |
| `details` | valideringsfel, per fält |
| `x-correlation-id` | **finns på alla svar**, krävs av Kivras support |

4xx = fel i begäran (rätta och försök inte igen). 5xx = säkert att försöka
igen.

Koder specen nämner (design D9):

| Kod | Betydelse |
|---|---|
| `40001` | valideringsfel (se `details`) |
| `40009` | fel SSN-format |
| `40012` | ogiltig typ |
| `40024` | ingen mottagare |
| `40028` | otillåten filtyp |
| `40044` | OCR-referensen ogiltig |
| `42900` | för många anrop |

## Webhooks (betalningar)

### Definition — `/v2/webhooks/payments`

| Metod | Syfte |
|---|---|
| POST | skapa; svaret innehåller **`secret`** (256-bit base64) |
| GET | lista |
| PATCH | ändra; nytt `secret` kan komma (båda används i 72 h) |
| DELETE | ta bort |
| POST `…/{id}/test` | begär testleverans |

Body: `url` (**måste vara HTTPS**, ingen reserverad domän, minst en IPv4-adress
utanför reserverade intervall), `cid_filter`, `tkey_filter`, `types[]`
(`instant`/`bank`/`autogiro`), `events[]`
(`scheduled`/`settled`/`failed`/`declined`).

### Leverans — signatur (Standard Webhooks)

| Header | Betydelse |
|---|---|
| `webhook-id` | uuid, unikt för leveransen |
| `webhook-timestamp` | unix-sekunder |
| `webhook-signature` | `v1,<base64> …` (flera signaturer möjliga) |

Signerad sträng = `webhook-id.webhook-timestamp.<rå body>`, HMAC-SHA256 med
`secret`. Svara **200 inom en sekund**; annars försöker Kivra igen upp till
10 gånger med ökande intervall (~75 timmar).

### Payload

`id`, `timestamp`, `type` (`payment_callback` | `invoice_declined`), `data`.

`payment_callback`-data: `content_key`, `payment_type`
(`instant`/`bank`/`autogiro`), **`payment_event`** (`settled`/`scheduled`/
`failed`), `event_time`, **`amount`** (sträng), **`currency`**,
`remittance_type` (`SE_OCR`/`TENANT_REF`), **`remittance_string`**,
`due_date`, `pay_date`, `destination_account_type`, `destination_account`,
`swish_alias`, …

`invoice_declined`-data: `content_key`, `due_date`, `remittance_type`,
`remittance_string`, `event_time`, `content_type` (`invoice.renewal` |
`invoice.donation` — alltså **inte** vår typ `invoice`).

## Vad modulen hämtar och vad den inte gör

- **Används:** `/v1/auth`, `/v2/tenant/{tenantKey}/content`,
  `usermatch/verified_email` (primärt), `usermatch/ssn` (när
  `partner_ssn` finns), `companymatch/vatnr` (framtida), webhook-API:et
  ovan.
- **Används inte:** `accounting.invoice` och `accounting.invoicecreditnote`
  (företagsmottagare — eget uppdrag, design D4), `responsive_part`,
  Partner API, Receipts API.
