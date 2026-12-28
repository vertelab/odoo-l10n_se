# Skatteverkets schema och exempel

Hämtade 2026-12-22 (rättade 2026-12-27) från Skatteverkets schemaserver.

| Fil | Källa |
|---|---|
| `begaran-1.1.xsd` | `https://xmls.skatteverket.se/se/skatteverket/skattered/begaran/V1.1/Begaran.xsd` |
| `Rot_V1.1.xml` | `https://xmls.skatteverket.se/se/skatteverket/skattered/begaran/V1.1/Rot_V1.1.xml` |
| `Rut_V1.1.xml` | `https://xmls.skatteverket.se/se/skatteverket/skattered/begaran/V1.1/Rut_V1.1.xml` |
| `Beslut-V1.json` | `https://xmls.skatteverket.se/se/skatteverket/skattered/beslut/V1/Beslut.json` |

Alla tre XML-filerna validerar mot XSD:n (verifierat 2026-12-27 med lxml 6.1.3).

## Nyheter i 1.1

- `Underentreprenor` och `Bemanningsforetag` är **obligatoriska** i `Arende`
  och anges med `true`/`false`.
- `xsi:nil` används inte längre — frivilliga element som saknar värde
  **utelämnas**.
- `Systemkontakt` är nytt och frivilligt: `Namn`, `Produktnamn` och 1–10
  `KontaktEpost`.

## Gemensamma regler för filen

- Utföraren kan bara lämna en begäran per **betalningsår** — alla köpare måste
  ha samma betalningsår.
- Max 100 ärenden per fil.
- Ett ärende kan inte vara tomt: minst ett arbetsområde räknas in.
- `BegartBelopp` och `BetaltBelopp` är heltal (`xs:long`), `BegartBelopp` ska
  anges för att få utbetalning.
- Vissa områden har inga timmar: "Anges inte för schablontyper".

## Uttalade beloppsregler (från e-tjänsten)

- Begärt belopp får vara större än betalt belopp (men inte tvärtom).
- Hanteras i begärandetjänsten.
