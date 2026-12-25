================
l10n_se_kivra_edi
================

Bridge between ``l10n_se_kivra`` and ``edi_base``: sends Kivra invoices
through the ``edi.envelope`` queue instead of posting synchronously.

Installs automatically when both ``l10n_se_kivra`` and ``edi_base`` are
installed (``auto_install``). Without ``edi_base`` the Kivra module posts
directly, as before — nothing here is required for Kivra to work.

What the bridge does
====================

``l10n_se_kivra`` builds the Kivra content payload, stores it on
``l10n_se_kivra.delivery`` (payload + sha256) and hands it to one seam,
``_kivra_transmit()``. This module overrides that seam:

* **one ``edi.envelope`` per invoice** on the ``kivra`` channel, with the
  stored payload as the envelope payload (the exact same bytes);
* ``cron.task`` (``edi_envelope_queue``) sends it — the Send & Print wizard
  no longer waits for the Kivra HTTP call;
* the enqueue is a transport, ``edi.transport.type.kivra``: ``pack`` hands
  the stored JSON to the envelope, ``send`` posts it and returns
  ``provider_ref`` = ``kivra-objkey``;
* a retry sends the same bytes through the same queue — Kivra's duplicate
  control is payload based, and the envelope keeps the payload it was
  created with.

Installed data
==============

* ``edi.transport`` *Kivra (Tenant API)* on the ``kivra`` channel,
  ``transport_type = kivra``.
* Format declarations for ``invoice`` and ``invoice.reminder``
  (``kivra-json`` / ``application/json``).

If the transport row is removed (or the channel is missing) the seam falls
back to posting directly — the Kivra module's own path. That is the guard
against a half-configured queue, not a silent fallback to another channel.

What stays in ``l10n_se_kivra``
===============================

``l10n_se_kivra.delivery`` remains the Kivra channel record (its own view,
the payment-webhook match by OCR number) — the envelope owns the queue state
and the event log. A later change may fold the delivery into the envelope;
this module does not do that.

Depends
=======

``l10n_se_kivra``, ``edi_base``.
