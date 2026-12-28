========================
e-faktura (internetbank)
========================

Sends invoices to private persons as **e-faktura in their internet bank**
through Bankgirot's XML format **BGC Invoice 1.3.10**, from the ordinary
Send & Print flow (one sending method: ``efaktura``).

The contract (element names, limits, seal posts) is in
``docs/efaktura-kontrakt.md``, quoting the manual's chapter numbers.

Connections
===========

One connection per company and **environment**: ``test`` and
``production``. They are separate records because Bankgirot wants a
separate seal key and a separate ``batch/@status``:

======  =============================================
Marker  Meaning for e-faktura internetbank
======  =============================================
``C``   Certification against Bankgirot (not forwarded)
``T``   Test against Bankgirot (not forwarded)
``P``   Production — forwarded to the recipient
======  =============================================

⚠ For *e-faktura företag* (B2B) both ``P`` and ``T`` are forwarded to the
recipient; for the internet bank only ``P`` is. If a file is addressed to a
printer or an e-mail recipient and that option exists, ``C``/``T`` is
delivered as well.

A company can have one connection per environment, and only an **active**
connection makes the sending method applicable.

What you need from the bank
===========================

Agreement Bankgiro number, customer number, a seal key (ordered through the
bank — it can only be printed once), a transport account, and for the
address register the endpoint and token the bank or technical partner gives
you.

Secrets (seal key, transport password, CAR token) are group-restricted:
only ``e-faktura Connection Manager`` can read them. A bookkeeper can send
an invoice without seeing them.

Recipient address
=================

The address is the internet bank address, stored on the partner:

* ``efaktura_bank_id`` — the bank identity (``SEB``, ``FSPA``, ``NB``, …)
* ``efaktura_bank_code`` — the clearing number (CLNR)
* ``efaktura_personnummer`` — 12 digits (CCYYMMDDnnnn)

A registry lookup **never changes** the address — it only sets the outcome.

Address register (CAR)
======================

The outcome of a lookup is ``ja``, ``nej`` or ``okänt``, stored with a
timestamp, a source and a validity period (default 30 days). A stored
outcome older than the validity period is looked up again — an old ``ja``
is never reused.

Three sources: the company's **own notification register** (imported),
the **CAR adapter** and manual status. ``okänt`` stops the send; it is
never assumed to be ``ja``.

⚠ **CAR is not a public API.** No public endpoint is documented, so there
is nothing to call until the bank or technical partner hands you one. The
adapter is configured with ``car_endpoint`` and ``car_token``; without
them it is inactive and makes **no call at all**.

⚠ **CAR becomes a requirement during 2027** (partner-connected April 2027,
directly connected December 2027 — the industry's timeline). The
connection is made **through the bank and a technical partner**, not by
this module. Until then the own notification register is a valid source.

Notification files (anmälan / avanmälan)
========================================

Bankgirot delivers notifications and removals in the autogiro format,
file name ``BFEP.IAGAG.K0[kundnummer]``, **80 characters per post**:
opening post, one or more notification/removal posts, total post.

* A **notification** post gives ``ja`` in the register.
* A **removal** post gives ``nej``.
* The same format is used to send an acknowledged notification back.

⚠ **Nordea and Swedbank have no register of acknowledged notifications.**
For those banks a removal applies per invoice issuer and the notification
happens through the invoice itself: **the first invoice works as an
automatic acknowledged notification** (amount, OCR reference, agreement
Bankgiro number, personal identity number, bank identity and due date).

Batching
========

One file holds many invoices: **one section per document type**
(``INV01`` debit, ``INV02`` credit) and one document per invoice. A
section never mixes document types.

* ``batch/@id`` is sent **empty** (Bankgirot makes it).
* ``section/@id`` is unique in the file, max **15 characters**.
* ``section`` and ``document`` ids: the document id is the OCR reference,
  max **25 characters**, and equals ``invoice/@id``.
* The file is **ISO-8859-1**, lines max **240 characters**, broken between
  closed elements, no leading tab.
* Files are split above ``batch_max_documents`` (default 500) and
  ``batch_max_bytes`` (default 60 MB).

⚠ Bankgirot's **duplicate control** for the internet bank: the same issuer
+ recipient + amount + due date + OCR/message + payment bankgiro number is
a duplicate and is rejected. A stored file hash means the same file is
only sent once.

Change protection (in the README sense: the seal)
================================================

Change protection is **mandatory** for files sent to Bankgirot. The module
implements **sealing** (TK 00 / TK 99) with HMAC SHA-256 (32 character
key) or Nexus Elektroniskt Sigill (36 digits). BgCom signing is a
transport/client matter and is documented as an alternative — set
``seal_signed_externally`` if the communication supplier signs the file.

A file **without** change protection is never sent: without a seal key and
without BgCom signing, building the file raises an error.

⚠ BGC Invoice 1.3.10 chapter 11.1 says the start and end posts are not
required **if** the format is BGC Invoice — but only after contacting
Bankgirot's e-faktura support and running tests. That exception must be
agreed; the module seals by default.

⚠ **The seal computation must be verified against Bankgirot.** The manual
gives the post layout (80 characters, fields and positions) and what the
seal covers, but not the exact computation of the condensate or the KVV
control value; Bankgirot's HMAC page is gone. The computation is isolated
in ``seal_condensate`` and ``seal_kvv`` so a correction touches one
function each. **No live file should be sent before that answer.**

Reporting — silence is acceptance
=================================

Bankgirot reports **only errors**, in an extended BGC Invoice format with
``batchStatus``, ``sectionStatus`` and ``statuses/status`` (four character
codes):

=====  ==========================================================
``VBxx``  File level — the whole file is rejected, nothing is read
``VSxx``  Section level — every invoice in the section is rejected
``VDxx``  Document level — that invoice is rejected
=====  ==========================================================

A file with **no** report is accepted when the waiting window has passed
(default ``waiting_window_days`` = 2; Bankgirot processes incoming files
after 02:00 on day 2). The status ``sent`` means "waiting for an answer".

⚠ **Printed invoices are never e-delivered.** ``totalDocumentsPrinted``
marks invoices sent to the printer; they get the status ``printed``.

The waiting window, the report parsing and the fetching of reports are
idle-safe: the same report file read twice changes nothing.

No silent fallback
==================

If the sending method is ``efaktura`` and the send cannot be made, the
module does **not** switch to e-mail, PDF or paper. The invoice stays
unsent until someone chooses another method.

Outside this change
===================

* **B2B (e-faktura företag)** — ``@distribution`` ``B2B``, BGC-ID and the
  business address register.
* Incoming e-faktura **into** Odoo.
* The **intermediator** role (``@messageID`` + ``@messageTimestamp``).
* **E-mail invoice** as a channel.
* A CAR client for an API nobody has documented.
