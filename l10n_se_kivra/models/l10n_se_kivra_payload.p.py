# -*- coding: utf-8 -*-
# Copyright 2026 Vertel Sverige AB (https://vertel.se)
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl.html).
"""Build the Kivra content payload.

One builder with a `type` dimension: the type decides whether payment
details and `retain` are allowed. A payable type requires
`payment_multiple_options` and may never carry `retain`; a non-payable type
(letter, salary slip) has no payment details and may use `retain` /
`retention_time`. An unknown type is rejected before any call.
"""

import base64
import logging

from odoo import _, models
from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)

# Kivra's content types (docs/kivra-kontrakt.md). The ones this module
# builds today are the payable invoice types, letter and salaryslip.
PAYABLE_TYPES = (
    'invoice', 'invoice.reminder', 'invoice.paymentnotice',
    'invoice.renewal', 'invoice.debtcampaign', 'invoice.debtcollection',
)

NON_PAYABLE_TYPES = (
    'letter', 'letter.creditnotice', 'letter.salary', 'letter.signed',
    'letter.form', 'salaryslip', 'invite.sign', 'invite.research',
    'invite.gift', 'invite.voucher', 'invite.kyc', 'registered.letter',
    'booking', 'ticket.event',
)

# Types that may carry `retain` / `retention_time` (Kivra answers 422
# otherwise).
# Kivra's list of types that may be retained. A plain `letter` may NOT
# (Kivra answers 422); `letter.salary`, `salaryslip` and `letter.signed` may.
RETAINABLE_TYPES = (
    'letter.creditnotice', 'letter.salary', 'letter.signed', 'salaryslip',
    'invite.sign',
)

ALL_TYPES = PAYABLE_TYPES + NON_PAYABLE_TYPES

# Kivra's subject should be short (up to 30-35 characters).
MAX_SUBJECT_LENGTH = 35


class L10nSeKivraPayload(models.AbstractModel):
    _name = 'l10n_se_kivra.payload'
    _description = 'Kivra Content Payload Builder'

    # ── Validation ─────────────────────────────────────────────────────

    def check_type(self, content_type):
        """Reject an unknown type before any call."""
        if content_type not in ALL_TYPES:
            raise UserError(_(
                "The Kivra content type '%s' is not known.", content_type))
        return content_type

    def is_payable(self, content_type):
        self.check_type(content_type)
        return content_type in PAYABLE_TYPES

    def is_retainable(self, content_type):
        self.check_type(content_type)
        return content_type in RETAINABLE_TYPES

    # ── Parts ──────────────────────────────────────────────────────────

    def pdf_part(self, name, pdf_bytes, content_type='application/pdf',
                 responsive=None):
        """One `parts[]` entry. `pdf_bytes` may be base64 or raw bytes."""
        if isinstance(pdf_bytes, str):
            data = pdf_bytes
        else:
            data = base64.b64encode(pdf_bytes or b'').decode('ascii')
        part = {
            'name': name or 'document.pdf',
            'data': data,
            'content_type': content_type,
        }
        if responsive:
            part['responsive_part'] = responsive
        return part

    def html_part(self, name, html_bytes):
        """A responsive HTML part (inside `responsive_part`)."""
        data = (html_bytes if isinstance(html_bytes, str)
                else base64.b64encode(html_bytes or b'').decode('ascii'))
        return {
            'name': name or 'document.html',
            'data': data,
            'content_type': 'text/html',
        }

    # ── Payment details ────────────────────────────────────────────────

    def payment_details(self, connection, amount, due_date, reference,
                        reference_type='SE_OCR', payable=True,
                        swish_enabled=None):
        """`payment_multiple_options` for a payable type (contract)."""
        swish_enabled = (connection.swish_enabled
                         if swish_enabled is None else swish_enabled)
        if payable and (amount is None or float(amount) <= 0):
            raise UserError(_(
                "A payable Kivra content needs a positive amount."))
        option = {
            'due_date': str(due_date),
            'amount': '%.2f' % float(amount or 0.0),
            'type': reference_type,
            'reference': (reference or '')[:25],
        }
        payment = {
            'payable': bool(payable),
            'method': connection.payment_method or 'bankgiro',
            'account': connection.account or '',
            'currency': 'SEK',
            'options': [option],
        }
        if not swish_enabled:
            payment['swish_alias'] = 'disable'
        elif connection.swish_alias:
            payment['swish_alias'] = connection.swish_alias
        return payment

    # ── The payload ────────────────────────────────────────────────────

    def build(self, connection, content_type, recipient, subject, parts,
              payment=None, retain=None, retention_time=None,
              extra=None):
        """The content payload for one recipient.

        `recipient` is a dict with exactly one of `email`, `ssn` or
        `vat_number`. `payment` is required for a payable type and refused
        for a non-payable one; `retain` is refused for a payable type.
        """
        self.check_type(content_type)
        if not subject:
            raise UserError(_("A Kivra content needs a subject."))
        identifiers = [key for key in ('email', 'ssn', 'vat_number')
                       if recipient.get(key)]
        if len(identifiers) != 1:
            raise UserError(_(
                "Exactly one recipient identifier (email, ssn or "
                "vat_number) is required."))
        payload = {
            'subject': (subject or '')[:MAX_SUBJECT_LENGTH],
            'type': content_type,
            'parts': list(parts or []),
        }
        payload[identifiers[0]] = recipient[identifiers[0]]
        if self.is_payable(content_type):
            if not payment:
                raise UserError(_(
                    "The Kivra type '%s' is payable and needs payment "
                    "details.", content_type))
            if retain:
                raise UserError(_(
                    "The Kivra type '%s' cannot be retained — Kivra "
                    "refuses retain for a payable type.", content_type))
            payload['payment_multiple_options'] = payment
        else:
            if payment:
                raise UserError(_(
                    "The Kivra type '%s' is not payable and cannot carry "
                    "payment details.", content_type))
            if retain:
                if not self.is_retainable(content_type):
                    raise UserError(_(
                        "The Kivra type '%s' cannot be retained.",
                        content_type))
                payload['retain'] = True
                if retention_time:
                    payload['retention_time'] = str(retention_time)
        if extra:
            payload.update(extra)
        return payload
