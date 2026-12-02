# Copyright 2026 Vertel Sverige AB (https://vertel.se)
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl.html).

{
    "name": "Swedish Credit Transfer (ISO 20022)",
    "summary": "Generate ISO 20022 XML payment files for Swedish domestic credit transfers (SEK)",
    "description": """
Usage
=====

1. Activate the payment methods under Invoicing > Configuration > Payment Methods.
   Three methods are available:
   - **20022 (IBAN, Bankgiro)** (pain.001.001.03) — handles both IBAN/BBAN and
     Bankgiro (7–8 digits) creditor accounts; the scheme is chosen per line.
   - **Swedbank MIG 2.0 (SEK)** — Swedbank's MIG 2.0 flavour.
   - **Autogiro (direktbetalning)** — collection; the bank produces the file.

2. Every method gets a payment mode (betalningssätt) automatically — one per
   company, on the company's first bank journal. Adjust the journal and fill in
   the bank agreement IDs. A method without a mode cannot produce a payment
   order, so the last mode of a method cannot be deleted.
   - **Bankgiro**: put your Bankgiro number (7–8 digits) in the journal's
     **Bankgiro-konto** field; the debtor account then follows the creditor
     (IBAN or Bankgiro) per payment group.
   - **Standard**: a bank account with IBAN on the journal.

3. Set **SE Initiating Party Identifier** on each payment mode — your bank agreement ID.
   The fields are shown on the mode only when the method has
   **Uses SE Agreement IDs** enabled (Autogiro does not).
   Format: 7–35 alphanumeric characters (A–Z, 0–9). A bankgiro number
   (7 digits, e.g. 993-8812) and an organisation number (e.g. 556219-3051)
   are both valid; separators such as '-' are removed when the file is
   generated.
   For Swedbank MIG 2.0: ``nnnnnnnnnORInnnn``.

4. Optionally set **SE Corporate Pay Agreement ID** for MIG 2.0.
   Format: ``nnnnnnnnnCPOnnnn``.

5. Ensure the company address has a **Town/City** set (mandatory from Nov 2026).

6. Create payment orders from the appropriate journal for each payment type.
   The generator auto-detects the account type and generates valid ISO 20022 XML.

Supported transaction types
---------------------------
- **IBAN** accounts → ``<IBAN>`` element.
- **Bankgiro** (7–8 digit account number) → ``<Othr><Id>`` + ``<SchmeNm><Prtry>BGNR``.
- **PlusGiro / BBAN** → ``<Othr><Id>`` + ``<SchmeNm><Cd>BBAN``.
    """,
    "version": "18.0.1.2.2",
    "license": "AGPL-3",
    "author": "Vertel Sverige AB, Odoo Community Association (OCA)",
    "website": "https://vertel.se/apps/odoo-l10n_se/l10n_se_credit_transfer",
    "category": "Banking",
    "depends": [
        "account_payment_order",
        "account_payment_order_pending",
        "account_banking_pain_base",
    ],
    "data": [
        "data/account_payment_method.xml",
        "views/account_payment_mode.xml",
        "views/account_payment_order.xml",
        "views/account_payment_method.xml",
        "views/account_journal.xml",
    ],
    "demo": ["demo/demo_data.xml"],
    "post_init_hook": "post_init_hook",
    "installable": True,
    "auto_install": False,
}
