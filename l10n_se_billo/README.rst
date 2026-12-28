==========
l10n_se_billo
==========

Send invoices to private persons through **Billo** from Odoo's ordinary
Send & Print flow.

Billo's Sender API is the documented way for a sender to reach a recipient
who has Billo. The module adds one sending method (``billo``) next to email
and Peppol: a connection per company and environment, recipient matching
before anything is sent (``retain`` is never used for a payable type), an
invoice payload with the PDF and the payment details (bankgiro/plusgiro +
the invoice's own OCR reference), a stored payload so a retry is
byte-identical, and webhooks that register read and payment receipts.

The contract the module builds on is in ``docs/billo-kontrakt.md``.

Environments
============

Sandbox and production are two **separate connections** for the same
company: Billo has completely separate credentials, tenants and recipients
per environment.

============================  ===================================================
Sandbox                       ``https://sandbox-sender-api.billo.life``
Production                    ``https://sender-api.billo.life``
============================  ===================================================

The base URL is computed from the environment and never typed. The token
endpoint lives on another host (``[-identity].billo.life/connect/token``)
and is computed from the same environment.

Duplicate control is **off** in sandbox — the same payload can be sent again
while testing; in production only the first byte-identical payload is
delivered (``generated_at`` is excluded from the comparison).

Connection
==========

Accounting → Configuration → Billo → Connections. A connection holds:

* ``environment`` (sandbox / production) and the credentials Billo gives
  you: ``client_id``, ``client_secret``, ``tenant_key`` (the tenant's
  supplier-UUID in lower case, it goes into the URL path).
* Payment details: ``payment_method`` (``1`` bankgiro / ``2`` plusgiro) and
  ``account``.
* Webhook: ``webhook_secret`` and ``webhook_url`` (computed).

**The credentials are group-restricted.** Only users in
``Billo Connection Manager`` can read the client secret, tenant key and
webhook secret. An ordinary accounting user can send an invoice through
Billo without being able to read them.

A token is fetched once (OAuth2 client credentials, ``POST /connect/token``
as form data) and cached on the connection until it expires (8 hours,
``expires_in: 28800``). A 401 renews the token once and retries the call.

Recipient matching
==================

Billo's ``POST /v1/tenant/{tenantKey}/usermatch`` is called **before**
anything is sent, and only a matched identifier is sent:

* The **personal identity number** from ``partner_ssn``
  (``social_sec_nr``), normalised to ``YYYYMMDDnnnn`` without hyphens.
  Without ``partner_ssn`` installed there is no ssn and the method is not
  applicable.

The module never stores a personal identity number of its own and never
changes ``social_sec_nr``. The partner has a **Check Billo** button and a
``Billo Recipient`` status (not checked / in Billo / not in Billo).

The client also supports ``usermatch/upi``, ``usermatch/passport`` and
``companymatch/vatnr``, but those are not selectable in Send & Print in this
change.

An ``invoice`` **cannot be retained** — Billo forbids ``retain`` for payable
content ("must never be set to true for payable content"). A recipient who
is not in Billo has to be matched first. For the non-payable types
``letter.salary`` and ``letter.creditnotice``, ``retain`` and
``retention_days`` may be used with an agreement.

Sending
=======

Set ``Invoice sending`` = *via Billo* on the partner, or pick *Billo* in
Send & Print. The method is applicable only to an outgoing invoice in SEK
to a private person with a matched recipient and an active connection; each
non-applicable case shows a warning naming the reason.

The payload is an ``invoice``: the rendered PDF (base64 in ``files[]`` with
``name``, ``data`` and ``content_type``), a subject, and
``context.invoice.payment`` with the company's payment account, SEK, the
**remaining** amount (``amount_residual`` as ``total_owed``), the due date
and a ``SE_OCR`` reference equal to the invoice's ``ocr_number`` from
``l10n_se_ocr`` — the same number that is printed on the invoice. The
payment ``method`` is ``1`` (bankgiro) or ``2`` (plusgiro).

A ``responsive_part`` (HTML) may be attached to a file. It is validated
before anything is sent: no ``<script>``, no ``javascript:`` URL and no
external resource.

A delivery (``l10n_se_billo.delivery``) is stored per invoice with the
exact payload and its SHA-256, the ``object_key`` (Billo's ``billo-objkey``
header), the HTTP status, the error code and the message. The payload is
stored **before** the call so a retry sends the same bytes: Billo's
duplicate control is payload based, and a re-generated PDF would count as a
new delivery.

There is **no silent fallback**: if the Billo send fails the module does
not send by email. The invoice stays unsent until the user picks another
method.

Content types
=============

The payload builder is type-driven. Billo refuses unknown types, so the
module refuses them before any call:

=========================================  ==============  ===========
Type                                       Payable         ``retain``
=========================================  ==============  ===========
``invoice``                                yes             no
``invoice.reminder``                       yes             no
``invoice.debtcampaign``                   yes             no
``invoice.renewal``                        yes             no
``invoice.debtcollection``                 yes             no
``letter``                                 no              no
``letter.salary``                          no              yes
``letter.creditnotice``                    no              yes
=========================================  ==============  ===========

Salary slips (``letter.salary``) and the salary run belong to a separate
change in ``odoo-l10n_se_payroll``: this module exposes the type and the
client, nothing more.

Webhooks
========

Every connection has a public URL, ``/l10n_se_billo/webhook/<id>``. The
first subscription is set up by Billo support; after that *Sync Webhook*
reads the subscriptions (``GET /v1/webhook``), fills the secrets missing
from the answer out of the connection and puts the full list back
(``PUT /v1/webhook``). A ``PUT`` without an existing configuration answers
404 — the message says to contact Billo first.

The signature is verified against the **raw body** (Standard Webhooks:
``webhook-id.webhook-timestamp.raw-body`` signed with HMAC-SHA256, constant
time comparison, a five-minute timestamp window). A valid delivery is stored
in ``l10n_se_billo.webhook.event`` and answered 2xx at once — the booking
happens in the cron, not in the request.

Unique on ``webhook_id`` — Billo retries the same delivery up to five times
(30 s, 10 min, 1 h, 3 h, 6 h) with the same ``webhook-id`` and the payment
must never be applied twice.

* ``InvoiceRead`` / ``ReceiptRead`` / ``LetterRead`` → marks the delivery
  read (``read_at``).
* ``InvoicePaid`` → matches ``remittance_string`` against the invoice's OCR
  number **and** the amount, then registers the payment.
* An unknown reference books nothing and is flagged for review.

The event type is read from the ``X-Billo-Event-Type`` header; the raw body
is stored so new fields are not lost.

Limits
======

* The whole JSON object for one recipient must be **< 10 MB**. The module
  checks the size **before** the call (Billo answers 413 above that).
* **50 contents per recipient and minute** — the module counts the sent
  deliveries of the recipient in the last minute and refuses above that.
* A recipient who opted out is not in the match; the error code ``40105``
  means the recipient cannot receive content from this tenant. It is shown
  as a clear message and never turns into a fallback.

Errors
======

Billo answers ``{"code": 404, "short_message": "...",
"long_message": "..."}``. The code, the short message and the long message
are stored on the delivery; the known codes (``40105``, ``413``) are
translated to a clear message. **5xx and network errors are retryable, 4xx
are not.**

Configuration
=============

1. Install ``l10n_se_billo`` (depends on ``account`` and ``l10n_se_ocr``).
2. Ask Billo for sandbox credentials (``support@billo.life``) and create the
   sandbox connection.
3. Check matching, send (invoice and letter), duplicate control in a mock,
   and the webhook signature.
4. Set the webhook up at Billo first; then register URL, secret and events
   with the button.
5. Create the production connection and set
   ``invoice_sending_method = billo`` on the partners concerned.

Rollback: deactivate the connection (the sends become not applicable) and
remove the subscription. Invoices already sent are not affected.

Test
====

All 67 tests run against a mocked HTTP transport::

    checkmodule -d <test-DB> -m l10n_se_billo -t -l test
