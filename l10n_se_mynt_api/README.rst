l10n_se: Mynt Partner API
=========================

The shared base for Mynt's three integration levels — **Light**, **Native**
and **White Label**: a connection per company and environment, a thin
idempotent client, the transaction webhook and the booking into the same
``account.card.statement`` and ``account.move`` that the CSV/ZIP import in
``l10n_se_mynt`` creates.

The CSV/ZIP import is untouched and stays the fallback. What a level may do
is defined in the level's own change (``l10n-se-mynt-light``,
``l10n-se-mynt-native``, ``l10n-se-mynt-white-label``) — this module only
knows which level a connection has.

**Kontraktet:** ``docs/mynt-kontrakt.md`` (fält, statuskoder,
externalId-regler, webhook-format, priser med källa och datum).

Environments and URLs
---------------------

| Environment | API root | Onboarding host |
|---|---|---|
| Development | ``https://partner-api.dev.mynt.se`` | ``https://api.mynt.dev.com`` |
| Production | ``https://partner-api.mynt.se`` | ``https://api.mynt.com`` |

The dev and prod environments have separate URLs, separate tokens and
separate IP allowlists — they are two connections. Production requires an
**IP allowlist**; our outbound IPs are given to Mynt before go-live.

⚠️ **Q1 (open):** Mynt's own documentation says ``partner-api.mynt.se`` for
the API root but ``api.mynt.com/v1/companies/generate-onboarding-url`` for
the onboarding link. ``onboarding_base_url`` is a **separate field** so the
value can change without a code change.

The level field
---------------

``level`` is ``light`` (default), ``native`` or ``white_label``. A change to
a level whose own module is not installed is **refused** with a message that
names the missing module (D9). The change is logged on the connection.

Credentials
-----------

``partner_api_token`` and ``webhook_token`` are group-restricted
(``l10n_se_mynt_api.group_mynt_api_manager``); an accounting user can read
the connection and its transactions, not the tokens.

``externalId`` — idempotency
----------------------------

Every creating call sends an ``externalId`` that is stored on the resource
**before** the call, and the same id is reused on a retry:

| Status | Outcome |
|---|---|
| 201 Created | created |
| 200 OK / 204 | already there (retry) |
| 409 Conflict | **stop** — no new id is generated automatically |
| 4xx | request error, not retried |
| 5xx / network | retryable with the same id |

The client ignores unknown fields and never relies on field order.

The webhook
-----------

One public route per connection:

```
POST /l10n_se_mynt_api/webhook/<webhook_slug>
```

The slug is random and set when the connection is created. Mynt is given the
full URL and the token header at integration time; we use
``partner-api-token`` (the same name as the API's header). An unknown slug is
404, a wrong token 403 (nothing stored).

The route **stores the raw payload** in ``l10n_se_mynt_api.event`` and answers
200 straight away. Booking, receipt handling and everything else happens in
the cron ``_cron_process_events`` (every 2 minutes), which takes pending rows
with ``FOR UPDATE SKIP LOCKED``, processes one event in a savepoint and
commits per event.

``event_key``: ``transaction:{id}:{rev}`` for transactions, the document id
for document events, ``card_assignment:{companyId}:{timestamp}`` for the
onboarding picks. The unique key ``(connection, event_key)`` is what makes
Mynt's retries for up to four days harmless.

Transactions
------------

| Status | Behaviour |
|---|---|
| ``RESERVED`` | stored, not booked |
| ``SETTLED`` | booked once (a higher ``rev`` updates the row, not the entry) |
| ``CANCELLED`` | a booked transaction is **flagged for review** — never silently reversed |
| ``REJECTED`` | stored for support, not booked |

A lower or equal ``rev`` is ignored, so a ``SETTLED`` that arrives before a
``RESERVED`` keeps ``SETTLED``.

A transaction that cannot be linked to a local card or person is stored as
**unlinked** and is **not** booked; no person is created from the payload's
name.

Booking
-------

A ``SETTLED`` transaction creates the same ``account.card.statement`` and
``account.move`` as the CSV import, through the shared
``l10n_se_mynt.booking`` helper in ``l10n_se_mynt``:

- the journal is the connection's ``journal_id`` (a card journal);
- the expense account is the connection's ``expense_account_id`` — the
  webhook carries no account (the CSV has an ``Account`` column);
- ``checked = False`` and ``missing_receipt`` until the receipt is there;
- a positive amount is a ``Top up`` and is linked as a **repayment**, not a
  purchase invoice on the statement;
- a row that was already imported from CSV/ZIP is recognised conservatively
  (date + amount + merchant) and not booked again (D10).

Documents
---------

Webhooks with a PDF reference (credit invoice, reminder, top-up receipt) are
stored in ``l10n_se_mynt_api.document``. The PDF is fetched into an
attachment (cron every 10 minutes) and linked to the entry when the match is
**unambiguous** — the same ``sourceInvoiceId``, or amount + date. Otherwise it
waits in ``to_review``.

Card assignment
---------------

``card_assignment_requested`` from the onboarding is stored in
``l10n_se_mynt_api.pick`` as information only. Nothing is created from it:
persons and cards are created by us through the API with the same
``externalId``.

Onboarding, KYC and deposit
---------------------------

- ``action_mynt_get_onboarding_url`` fetches the link and stores it on the
  connection with a timestamp.
- ``action_mynt_send_onboarding_people`` posts ``people[]`` (``externalId``,
  ``name``) to the link.
- ``action_mynt_check_kyc`` reads the KYC and credit status **from Mynt
  only** — it can never be set locally. Deposit details
  (``getDepositInfo``) are shown only when KYC is approved; ``null`` means
  "no top-up yet", not an error.

Prices (D11)
------------

Mynt's published list price is the **end customer's** price. **The partner's
price for Partner API / Native / White Label is not published** — it is
requested from Mynt, never derived from the list price. See
``docs/mynt-kontrakt.md`` for the list price with its source and date.

Versions
--------

- 18.0.1.0.0 — first version: connection, client, webhook, booking,
  documents, onboarding picks.
