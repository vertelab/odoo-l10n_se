# Billo Sender API — kontraktet modulen bygger på

Verifierat mot <https://developer.billo.life> 2026-12-22 (samma källa som
`openspec/changes/l10n-se-billo/design.md` §"Kontraktet"). Det här är
fälten och grindarna koden får förlita sig på. Ändrar Billo något ska den
här filen uppdateras först.

## Miljöer

| Miljö | Sender API | Token |
|---|---|---|
| Sandbox | `https://sandbox-sender-api.billo.life` | `https://sandbox-identity.billo.life/connect/token` |
| Produktion | `https://sender-api.billo.life` | `https://identity.billo.life/connect/token` |

URL-struktur: `https://[sandbox-]sender-api.billo.life/v1/tenant/{tenantKey}/…`

Sandbox och produktion är **helt skilda** — olika klientuppgifter, olika
tenants, olika mottagare. `tenant_key` är tenantens supplier-UUID i gemener.

## Autentisering — `POST /connect/token`

`Content-Type: application/x-www-form-urlencoded`

Body: `grant_type=client_credentials`, `client_id`, `client_secret`.

⚠ Dokumentationen säger "base64 encoded" i texten men visar
`--data-urlencode` i exemplet. **Följ exemplet (form-data).**

Svar 200:

| Fält | Typ | Betydelse |
|---|---|---|
| `access_token` | string | skickas som `Authorization: Bearer …` |
| `expires_in` | integer | **28800** sekunder (8 timmar) |
| `scope` | string | `billo.v1.tenant.{tenant-key}.*` |
| `token_type` | string | `bearer` |

Ogiltig token → **401**. En ny tenant kräver ny autentisering (scopen
uppdateras).

## Innehåll — `POST /v1/tenant/{tenantKey}/content`

Svar **201** med header `billo-objkey` (hex) och `location`.

### Krav

| Fält | Krav |
|---|---|
| `subject` | krävs |
| `files[]` | krävs, minst en fil |
| `ssn` / `vat` / `upi` / `passport` | **exakt en** av dem |

Identifierarformat:

| Fält | Format | Exempel |
|---|---|---|
| `ssn` | `YYYYMMDDnnnn` (12 siffror, **utan** bindestreck) | `191212121212` |
| `vat` | `SE` + 10 siffror + `01` | `SE559138671801` |
| `upi` | — | — |
| `passport` | — | — |

### `files[]`

| Fält | Typ | Betydelse |
|---|---|---|
| `name` | string | filnamn |
| `data` | string | **ren base64** (ingen data-URI) |
| `content_type` | string | t.ex. `application/pdf` |
| `responsive_part` | object? | `{name, data, content_type}` (t.ex. HTML) |

`responsive_part` får **inte** innehålla javascript, externa resurser
eller spårlänkar.

### Valfria fält

- `generated_at` — ISO 8601, styr sortering, **undantas** från duplicate
  control.
- `type` — se tabellen nedan. **Okända typer avvisas.**
- `retain` (bool, default `false`), `retention_days` (int) — se grindarna.

### Tillåtna typer

| Typ | Betalbart | Retain |
|---|---|---|
| `letter` | nej (standard för icke-betalbart) | nej |
| `letter.salary` | nej | **ja** |
| `letter.creditnotice` | nej | **ja** |
| `invoice` | ja (kräver giltigt `payment`) | **nej** |
| `invoice.reminder` | ja | nej |
| `invoice.debtcampaign` | ja | nej |
| `invoice.renewal` | ja | nej |
| `invoice.debtcollection` | ja | nej |
| `booking` | nej | nej (utanför denna ändring) |

### `context.invoice.payment` (`additionalProperties: false`)

| Fält | Typ | Betydelse |
|---|---|---|
| `payable` | bool | krävs för `invoice` |
| `currency` | string | **SEK** |
| `due_date` | string | förfallodatum |
| `total_owed` | string | **återstående** belopp |
| `type` | string | `SE_OCR` eller `TENANT_REF` |
| `method` | string | `"1"` BG / `"2"` PG |
| `account` | string | bankgiro/plusgiro |
| `reference` | string | referensen (OCR vid `SE_OCR`) |
| `min_amount` | string? | — |

`context.invoice.invoice_reference` (string) — t.ex. `"Invoice Nr #123"`.

`context.booking[]` finns men är utanför denna ändring.

## Grindar

| Gräns | Värde |
|---|---|
| Per innehåll och mottagare | **10 MB** (hela JSON-objektet) |
| Payload | 10 MB → **413** vid överskridande (≈ 500 000 identifierare) |
| Per mottagare och minut | **50 innehåll** |

### Retain

`retain` är **förbjudet för betalbart innehåll** — Billo formulerar det
"must never be set to true for payable content". Tillåtet för t.ex.
`letter.salary` och `letter.creditnotice`, men **avtal krävs**.

### Duplicate control

**Endast produktion; avstängd i sandbox.** Exakt samma payload (utom
`generated_at`) ger OK men levereras bara första gången. En omgenererad PDF
ändrar payloaden och är därför en ny leverans.

### Opt-out

En mottagare som stängt av en tenant syns inte i matchning, men en
**45-dagars grace-period** tillåter ändå utskick. Mottagare som inte loggat
in på 12 månader är inte aktiva. En opt-out mottagare avvisas vid utskick
med felkod (t.ex. **`40105`**).

## Fel

Utökat JSON-format:

```json
{"code": 404, "short_message": "...", "long_message": "..."}
```

| HTTP | Betydelse | Klassning |
|---|---|---|
| 4xx | fel i begäran | omförsöks **inte** |
| 5xx | serverfel | **säker att försöka om** |
| 401 | ogiltig token | förnya token **en gång** |
| 413 | payload för stor | kontrolleras även före anrop |

## Mottagarmatchning

| Endpoint | Metod | Body | Svar |
|---|---|---|---|
| `/v1/tenant/{tenantKey}/usermatch` | POST | `{"ssns": [...]}` | `{"ssns": [...]}` (filtrerad) |
| `/v1/tenant/{tenantKey}/usermatch/upi` | POST | `{"upis": [...]}` | `{"upis": [...]}` |
| `/v1/tenant/{tenantKey}/usermatch/passport` | POST | `{"passports": [...]}` | `{"passports": [...]}` |
| `/v1/tenant/{tenantKey}/companymatch/vatnr` | POST | Vat-nummer | filtrerad |

`/user` och `/company` ger alla tillgängliga mottagare; `/diff/{diffId}`
ger ändringar.

## Webhooks

| Endpoint | Metod | Betydelse |
|---|---|---|
| `/v1/webhook` | GET | lista prenumerationer (**utelämnar `secret`**) |
| `/v1/webhook` | PUT | **ersätt hela listan** |

Prenumeration: `referenceId` (= tenantens **supplier-UUID i gemener**),
`url`, `secret`, `events[]`.

**Första webhooken sätts upp av Billo-support.** `PUT` utan befintlig
konfiguration ger **404**.

### Händelser

| Händelse | Header | Body |
|---|---|---|
| `InvoiceRead` | `X-Billo-Event-Type` | `document_id`, `event_time` |
| `ReceiptRead` | `X-Billo-Event-Type` | `document_id`, `event_time` |
| `LetterRead` | `X-Billo-Event-Type` | `document_id`, `event_time` |
| `InvoicePaid` | `X-Billo-Event-Type` | `document_id`, `due_date`, `pay_date`, `remittance_type`, `remittance_string`, `event_time`, `amount` (nummertal, t.ex. `125.50`), `currency`, ev. `destination_account`, `destination_account_type` |

### Signatur — Standard Webhooks

| Header | Betydelse |
|---|---|
| `webhook-id` | unik per leverans (samma vid retry) |
| `webhook-timestamp` | Unix-tid |
| `webhook-signature` | `v1,<base64(HMAC-SHA256)>` |

Signerad sträng = `webhook-id.webhook-timestamp.<rå body>`, HMAC-SHA256 med
tenantens `secret`.

Retry upp till **fem** gånger: 30 s, 10 min, 1 h, 3 h, 6 h — **samma
`webhook-id`**.

## GDPR

"Ingen personuppgift i metadata" — Billo kräver att integratorn inte lägger
PII i metadatafält utöver det som behövs (identifierare och betalning).
