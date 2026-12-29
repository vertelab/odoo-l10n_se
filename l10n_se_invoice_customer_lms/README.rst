================================
l10n_se: Kundfaktura — Utbildning
================================

Kurs i kundfakturering i Odoo 18 med skärmbilder från ett demobolag.

Innehåll
========

Fem sektioner, 17 slides:

1. **Fakturans innehåll och lagkrav** — vad fakturan är, de obligatoriska
   fälten enligt ML 17 kap 24§, löpnummer och förenklad faktura.
2. **Manuell kundfaktura** — formuläret, stegen från utkast till bokförd
   faktura, och konteringen (1510 / 3000 / 2611).
3. **Kreditnota och betalning** — varför en bokförd faktura aldrig raderas,
   delbetalning och Amount Due, betalningswizarden.
4. **Säljorder till faktura** — säljorderns statusar, kvantitet kvar att
   fakturera, Orders to Invoice och wizarden Create invoice(s).
5. **Manuellt test** — övning i fem steg med en skärmbild per steg.

Modulen innehåller enbart utbildningsinnehåll (``slide.channel`` och
``slide.slide``). Inga modeller, inga menyer, ingen affärslogik.

Beroenden
=========

``website_slides`` — eLearning. Inga andra beroenden: kursen kan installeras
ensam på vilken databas som helst.

Skärmbilder
===========

13 bilder i ``static/src/img/invoice/``, tagna 2026-12-29 i Odoo 18 mot
demobolaget **Aronssons Montage AB** (``account18_test``, id 4).

Bilderna visar Odoo 18.0. Vid uppgradering till 19/20 måste de fotas om.

För att ta om skärmbilderna:

1. logga in mot databasen via ``/web/login?db=<db>``
2. välj bolaget Aronssons Montage AB
3. fota med ``agent-browser`` i viewport 1440×1000
4. en bild som är bredare än 900 px skalas av ``max-width: 900px``

Bilderna ligger under ``static/src/img/`` med modulprefix — aldrig base64.
Det är vad som gör att ``/l10n_se_invoice_customer_lms/static/...`` svarar
HTTP 200 i portalvyn.

Fällda fall
===========

``.o_image`` är INTE för bilder i slide-innehåll. Klassen hör till
bilage-widgeten och ger 38×38 px med en filtypsikon. Använd
``class="o_slide_figure"`` på figuren och ``img-fluid`` på bilden.

Slides är deklarerade med ``noupdate="1"``. XML-ändringar slår därför inte
igenom vid moduluppgradering — de kräver en migrering (se
``l10n_se_reports_lms/migrations/`` för mönstret).

Licens
======

AGPL-3.
