===========================================
Sweden - ROT/RUT deduction (l10n_se_rotrut)
===========================================

ROT/RUT (husavdrag) on customer invoices, and the payout request to
Skatteverket as XML per schema 1.1.

Sources
=======

| Schema 1.1: ``https://xmls.skatteverket.se/se/skatteverket/skattered/begaran/V1.1/Begaran.xsd``
| Examples: ``Rot_V1.1.xml`` and ``Rut_V1.1.xml`` on the same server
| Decision file: ``.../skattered/beslut/V1/Beslut.json``
| Rules: "Villkor för rot- och rutavdrag 2026.14"
| "Regler för att importera fil till Rot & rut" (the e-service)

Copies live in ``static/xsd/`` — see ``static/xsd/SOURCES.md`` for the
dates and what changed in 1.1.

There is **no submission API**. The file is uploaded in the e-service
"Rot och rut – företag". This module builds and validates the file; it
never sends it.

Codes and percentages
=====================

``l10n_se.rotrut.code`` holds Skatteverket's work codes (schema 1.1):

| Type | Codes |
|---|---|
| ROT | BYGG, EL, GLASARBETE, MARKARBETE, MALNING_TAPETSERING, MURNING, VVS |
| RUT | BARNPASSNING, FLYTTJANSTER, IT_TJANSTER, KLAD_TEXTILVARD, MOBLERING, PERSONLIG_OMSORG, REPARATION_VITVAROR, SNOSKOTTNING, STADNING, TILLSYN_AVBOSTAD, TRADGARDSARBETE, TRANSPORT_TILL_FORSALJNING, TVATT_VID_TVATTINRATTNING |
| GRON_TEKNIK | INSTALLATION_LADDPUNKT, INSTALLATION_LAGRING, INSTALLATION_SOLCELLER |

The deduction is 30 % for ROT and 50 % for RUT (2026). Both are set per
company (``res.company.rotrut_rot_percent`` / ``rotrut_rut_percent``) and
can be changed without a migration. Green technology has its own rules
and is left at 0 % until configured.

The journal
===========

A sale journal is marked as a ROT/RUT journal (``is_rotrut``) with three
accounts:

| Field | Default |
|---|---|
| ``rotrut_workcost_account_id`` | BAS 3221 |
| ``rotrut_material_account_id`` | BAS 3222 |
| ``rotrut_receivable_account_id`` | BAS 1513, Kundfordringar – delad faktura |

BAS 3221 and 3222 are not in the 18.0 chart; they are created per company
by the post-init hook when the code is free. **No account changes its
type** — the 14.0 module set ``user_type_id`` in runtime, and that field
does not exist in 18.0 (it is ``account_type``).

The deduction
=============

The deduction is **one negative invoice line** on 1513, with no tax:

| Line | Account | Amount |
|---|---|---|
| Work | income (3221) | 10 000 |
| Deduction | 1513 | −3 000 |
| Customer receivable | 1510 | 7 000 |

The work line and the invoice totals are left alone: the total is right
because the line exists. The deduction line is ``display_type='product'``
on purpose — Odoo would otherwise turn a receivable line into a payment
term and drop it from the total. Odoo's rule "a receivable line must be a
payment term" is relaxed for this one line only.

A line marked ``is_material`` gets 0 % and needs a work code: material is
claimed together with the work, never on its own.

The payout request
==================

From selected invoices, the wizard "Create payout request" builds the
XML file:

* ``NamnPaBegaran`` (max 16 characters), ``TypAvBegaran`` (ROT, RUT or
  GRON_TEKNIK), ``Utforare`` (the company's ``rotrut_orgnr``, falling back
  to ``company_registry``/``vat``) and one ``Arende`` per invoice.
* ``FakturaNr`` is ``rotrut_invoice_ref`` — set once when the request is
  created and kept even if the invoice is renamed. The decision file
  matches on it.
* ``Underentreprenor`` and ``Bemanningsforetag`` are always written
  (mandatory in 1.1). Missing optional elements are omitted — no
  ``xsi:nil``.
* The file is stored as an ``ir.attachment`` on the request with its
  sha256. Downloading it again gives the same bytes.

Validation before the file is written
-------------------------------------

* the invoice must be posted (the number is the ``FakturaNr``)
* ROT, RUT and green technology cannot be mixed in one file
* requested ≤ paid; requested + paid ≤ work cost
* the payment date must not be in the future
* the buyer must have a personal or organisation number, and cannot be
  the executor
* the buyer must be at least 18 in the payment year
* at most 100 ärenden per file
* at least one work line per invoice

The buyer's number comes from ``partner_ssn.social_sec_nr`` when that
module is installed; otherwise from ``company_registry`` (organisation
number). The module stores no personal number of its own.

The decision file
=================

"Import decision file" reads Skatteverket's JSON export
(``{version, utforare, beslut: [{namn, referensnummer, arenden:
[{personnummer, fakturanummer, godkantBelopp}]}]}``), shows what matches
before anything is written, and puts the approved amount and the
reference on the invoice. Unknown invoice numbers are reported, never
turned into new records.

Known limits
============

* No automatic submission (there is no API).
* The buyer's remaining annual ceiling is not tracked — Skatteverket
  decides; the module cannot stop on an old sum.
* A credit note with a deduction is left to the e-service.
* Green technology has no percentage of its own yet.
