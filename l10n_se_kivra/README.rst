===========
l10n_se_kivra
===========

Send invoices to private persons through **Kivra** from Odoo's ordinary
Send & Print flow.

Kivra's Tenant API is the documented way for a sender to reach a recipient
who has Kivra. The module adds one sending method (``kivra``) next to email
and Peppol: a connection per company and environment, recipient matching
before anything is sent, an invoice payload with the PDF and the payment
details (bankgiro/plusgiro + the invoice's own OCR reference), a stored
payload so a retry is byte-identical, and payment webhooks that book the
payment on the invoice.

The contract the module builds on is in ``docs/kivra-kontrakt.md``.

Environments
============

Sandbox and production are two **separate connections** for the same
company: Kivra has completely separate credentials, tenants and recipients
per environment.

============================  ===========================================
Sandbox                       ``https://sender.sandbox-api.kivra.com``
Production                    ``https://sender.api.kivra.com``
============================  ===========================================

The base URL is computed from the environment and never typed. Duplicate
control is **off** in sandbox — the same payload can be sent again while
testing; in production only the first byte-identical payload is delivered.

Connection
==========

Accounting → Configuration → Kivra → Connections. A connection holds:

* ``environment`` (sandbox / production) and the credentials Kivra gives
  you: ``client_id``, ``client_secret``, ``tenant_key`` (hexadecimal).
* Payment details: ``payment_method`` (bankgiro / plusgiro), ``account``,
  and optionally ``swish_alias`` / ``swish_enabled``.
* Webhook: ``webhook_secret``, ``webhook_definition_id``, and the two
  filters.

**The credentials are group-restricted.** Only users in
``Kivra Connection Manager`` can read the client secret, tenant key and
webhook secret. An ordinary accounting user can send an invoice through
Kivra without being able to read them.

A token is fetched once (OAuth2 client credentials, ``/v1/auth``) and
cached on the connection until it expires (8 hours).

Recipient matching
==================

Kivra's ``usermatch`` is called **before** anything is sent, and only a
matched identifier is sent:

1. The partner's **email** (``usermatch/verified_email``) — primary.
2. The **personal identity number** from ``partner_ssn``
   (``social_sec_nr``), normalised to ``YYYYMMDDnnnn`` — only when
   ``partner_ssn`` is installed and there is no email.

The module never stores a personal identity number of its own and never
changes ``social_sec_nr``. The partner has a **Check Kivra** button and a
``Kivra Recipient`` status (not checked / in Kivra / not in Kivra).

An ``invoice`` **cannot be retained** (Kivra answers 422) — a recipient who
is not in Kivra has to be matched first. That is why the matching happens
before the send.

Sending
=======

Set ``Invoice sending`` = *via Kivra* on the partner, or pick *Kivra* in
Send & Print. The method is applicable only to an outgoing invoice in SEK
to a private person with an active connection and a matched recipient; each
non-applicable case shows a warning naming the reason.

The payload is an ``invoice``: the rendered PDF (base64), a subject, and
``payment_multiple_options`` with the company's payment account, SEK, the
**remaining** amount (``amount_residual``), the due date and a ``SE_OCR``
reference equal to the invoice's ``ocr_number`` from ``l10n_se_ocr`` — the
same number that is printed on the invoice.

A delivery (``l10n_se_kivra.delivery``) is stored per invoice with the
exact payload, its SHA-256, the ``content_key`` (Kivra's ``kivra-objkey``),
the HTTP status, the error code and the correlation id. The payload is
stored **before** the call so a retry sends the same bytes: Kivra's
duplicate control is payload based, and a re-generated PDF would count as a
new delivery.

There is **no silent fallback**: if the Kivra send fails the module does
not send by email. The invoice stays unsent until the user picks another
method.

Payment webhooks
================

Every connection has a public URL, ``/l10n_se_kivra/webhook/<id>``.
*Register Webhook* creates the definition at Kivra
(``POST /v2/webhooks/payments``) and stores the returned secret; *Test
Webhook* asks for a test delivery.

The signature is verified against the **raw body** (Standard Webhooks:
``webhook-id.webhook-timestamp.raw-body`` signed with HMAC-SHA256, constant
time comparison, a five-minute timestamp window). A valid delivery is stored
in ``l10n_se_kivra.webhook.event`` and answered 200 at once — the booking
happens in the cron, not in the request (Kivra's deadline is one second).

Unique on ``webhook_id`` + ``event_id`` — Kivra retries the same delivery
up to ten times and the payment must never be applied twice.

* ``payment_callback`` with ``settled`` → matches ``remittance_string``
  against the invoice's OCR number **and** the amount, then registers the
  payment.
* ``scheduled`` / ``failed`` → logged on the invoice, nothing booked.
* ``invoice_declined`` → logged and ignored (it is for ``invoice.renewal`` /
  ``invoice.donation``, not the ``invoice`` type this module sends).
* An unknown reference books nothing and is flagged for review.

Reminders and more content types
================================

``send_reminder(invoice)`` sends the type ``invoice.reminder`` with the
same OCR reference. **The scheduling belongs to ``account_due_reminder``** —
this module creates no reminder cron.

The payload builder is type-driven: payable types require
``payment_multiple_options`` and may never carry ``retain``; non-payable
types (``letter.salary``, ``salaryslip``, ``letter.creditnotice``, …) have
no payment details and may use ``retain`` / ``retention_time``. An unknown
type is refused before any call.

Limits
======

* The whole JSON object for one recipient must be **< 1 MB** (2 MB with a
  ``responsive_part``). The module checks the size **before** the call.
* 50 contents per recipient per minute.
* ``retain`` is only allowed for ``letter.creditnotice``, ``letter.salary``,
  ``letter.signed``, ``salaryslip`` and ``invite.sign``.
* 4xx = a problem with the request; 5xx = safe to retry.
* The webhook URL needs HTTPS and a host that resolves to a public IPv4
  address (Kivra checks).

Known limits
============

* **Company recipients are out of scope.** Kivra's structured
  ``accounting.invoice`` / ``accounting.invoicecreditnote`` (with
  ``vat_number``) is a separate task; an invoice to a company is not
  applicable for this sending method.
* ``responsive_part`` (HTML) is not built — the 1 MB limit applies.
* The connection's credentials live in Odoo's group-restricted fields, not
  in keykeep. A database backup operator can read them; that is the same
  trade-off Karelia Labs notes for their fields. Rotation happens through
  Kivra.

Depends
=======

``account``, ``l10n_se_ocr``. Optional: ``partner_ssn`` (for the personal
identity number).
