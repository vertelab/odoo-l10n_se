==========================================
l10n_se: Moms och arbetsgivardeklaration
==========================================

Kurs i svensk momsredovisning och arbetsgivardeklaration (AGI) i Odoo 18,
med skärmbilder från ett demobolag.

Innehåll
========

Fem sektioner, 16 slides:

1. **Momsens grunder** — vad moms är, klass 26-kontona, hur skattesatserna
   är uppbyggda i Odoo (G/S, Sale/Purchase).
2. **Momsrapporten** — wizarden VAT Report, datumintervall, Target Moves,
   Based On, och rapportens rader per momskod.
3. **Momsdeklarationen** — modellen `account.vat.declaration`, kravet på
   redovisningsmetod, Beräkna, Show Report och ruta för ruta (SKV 4700).
4. **Arbetsgivardeklaration (AGI)** — rutor 50/51/52/81/82, hur AGI skapas
   från en lönekörning, och vad en beräknad AGI visar.
5. **Manuellt test** — övning i fem steg med en skärmbild per steg.

Modulen innehåller enbart utbildningsinnehåll (``slide.channel`` och
``slide.slide``). Inga modeller, inga menyer, ingen affärslogik.

Beroenden
=========

``website_slides`` — eLearning. Kursen kan installeras ensam på vilken
databas som helst.

Förkunskaper i miljön där kursen används
========================================

Kursen **och** deklarationerna kräver två saker i bolaget:

1. **Redovisningsmetod** (``res.company.accounting_method``) — sätts under
   *Bokföring → Inställningar*. Utan den vägrar Odoo beräkna momsdeklarationen
   med *"Accounting method is not configured for company X"*.
   Värden: ``invoice`` (faktureringsmetod) eller ``cash`` (kontantmetod).

2. **Skattetabell på medarbetaravtalen** (``hr.contract.table_number`` och
   ``prel_tax_tabel``) — utan dem blir preliminärskatten 0,00 och därmed
   **ruta 82 = 0** i AGI:n. Modulen ``l10n_se_payroll_taxtable`` innehåller
   tabellerna; avtalet måste peka på dem.

Om dessa saknas i en demodatabas blir kursen rätt men bilderna visar en
deklaration med noll i vissa rutor.

Skärmbilder
===========

10 bilder i ``static/src/img/vat/``, tagna 2026-12-30 i Odoo 18 mot
demobolaget **Aronssons Montage AB** (``account18_test``, id 4).

Bilderna visar Odoo 18.0. Vid uppgradering till 19/20 måste de fotas om.

Licens
======

AGPL-3.
