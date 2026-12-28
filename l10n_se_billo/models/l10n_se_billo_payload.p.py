# Copyright 2026 Vertel Sverige AB (https://vertel.se)
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl.html).
"""Build the Billo content payload.

One builder with a `type` dimension: the type decides whether payment
details and `retain` are allowed. A payable type requires
`context.invoice.payment` and may never carry `retain`; a non-payable type
(`letter`, `letter.salary`, `letter.creditnotice`) has no payment details
and may use `retain` / `retention_days` — the latter only when Billo allows
it (letter.salary, letter.creditnotice). An unknown type is rejected before
any call.

The contract is in `docs/billo-kontrakt.md`.
"""

import base64
import logging
import re

from odoo import _, models
from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)

# Billo's content types (docs/billo-kontrakt.md). Unknown types are refused
# by Billo, so the module refuses them before any call.
PAYABLE_TYPES = (
    'invoice', 'invoice.reminder', 'invoice.debtcampaign',
    'invoice.renewal', 'invoice.debtcollection',
)

NON_PAYABLE_TYPES = (
    'letter', 'letter.salary', 'letter.creditnotice', 'booking',
)

ALL_TYPES = PAYABLE_TYPES + NON_PAYABLE_TYPES

# Types that may carry `retain` / `retention_days`. Billo forbids retain
# for payable content ("must never be set to true for payable content") and
# requires an agreement for the rest.
RETAINABLE_TYPES = (
    'letter.salary', 'letter.creditnotice',
)

# A responsive HTML part must not contain javascript or external resources
# (docs/billo-kontrakt.md).
_SCRIPT_RE = re.compile(r'<\s*script', re.IGNORECASE)
_EXTERNAL_RE = re.compile(
    r'(src|href)\s*=\s*["\']?\s*(https?:)?//', re.IGNORECASE)
_JS_URL_RE = re.compile(r'javascript\s*:', re.IGNORECASE)


class L10nSeBilloPayload(models.AbstractModel):
    _name = 'l10n_se_billo.payload'
    _description = 'Billo Content Payload Builder'

    # ── Validation ─────────────────────────────────────────────────────

    def check_type(self, content_type):
        """Reject an unknown type before any call."""
        if content_type not in ALL_TYPES:
            raise UserError(_(
                "The Billo content type '%s' is not allowed.", content_type))
        return content_type

    def is_payable(self, content_type):
        self.check_type(content_type)
        return content_type in PAYABLE_TYPES

    def is_retainable(self, content_type):
        self.check_type(content_type)
        return content_type in RETAINABLE_TYPES

    # ── Files ──────────────────────────────────────────────────────────

    def pdf_part(self, name, pdf_bytes, content_type='application/pdf',
                 responsive=None):
        """One `files[]` entry. `pdf_bytes` may be base64 or raw bytes."""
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
        """A `responsive_part` (HTML): validated before anything is sent."""
        raw = html_bytes if isinstance(html_bytes, str) else \
            (html_bytes or b'').decode('utf-8', errors='replace')
        self.check_html(raw)
        return {
            'name': name or 'document.html',
            'data': base64.b64encode(
                raw.encode('utf-8') if isinstance(raw, str) else raw
            ).decode('ascii'),
            'content_type': 'text/html',
        }

    def check_html(self, html):
        """A responsive HTML must not contain javascript or external links."""
        html = html or ''
        if _SCRIPT_RE.search(html) or _JS_URL_RE.search(html):
            raise UserError(_(
                "The responsive HTML contains javascript. Billo does not "
                "allow it in responsive_part."))
        if _EXTERNAL_RE.search(html):
            raise UserError(_(
                "The responsive HTML refers to an external resource. Billo "
                "does not allow external resources in responsive_part."))
        return True

    # ── Payment details ────────────────────────────────────────────────

    def payment_details(self, connection, amount, due_date, reference,
                        reference_type='SE_OCR', payable=True):
        """`context.invoice.payment` for a payable type (contract).

        `total_owed` is the remaining amount, `reference` the OCR number
        (`SE_OCR`) and `method` `"1"` (bankgiro) or `"2"` (plusgiro).
        """
        if payable and (amount is None or float(amount) <= 0):
            raise UserError(_(
                "A payable Billo content needs a positive amount."))
        return {
            'payable': bool(payable),
            'currency': 'SEK',
            'due_date': str(due_date) if due_date else '',
            'total_owed': '%.2f' % float(amount or 0.0),
            'type': reference_type,
            'method': connection.payment_method or '1',
            'account': connection.account or '',
            'reference': reference or '',
        }

    # ── The payload ────────────────────────────────────────────────────

    def build(self, connection, content_type, recipient, subject, files,
              payment=None, invoice_reference=None, retain=None,
              retention_days=None, generated_at=None, extra=None):
        """The content payload for one recipient.

        `recipient` is a dict with exactly one of `ssn`, `vat`, `upi` or
        `passport`. `payment` is required for a payable type and refused
        for a non-payable one; `retain` is refused for a payable type.
        """
        self.check_type(content_type)
        if not subject:
            raise UserError(_("Billo content needs a subject."))
        if not files:
            raise UserError(_("Billo content needs at least one file."))
        identifiers = [key for key in ('ssn', 'vat', 'upi', 'passport')
                       if recipient.get(key)]
        if len(identifiers) != 1:
            raise UserError(_(
                "Exactly one recipient identifier (ssn, vat, upi or "
                "passport) is required."))
        payload = {
            'subject': subject,
            'type': content_type,
            'files': list(files),
        }
        payload[identifiers[0]] = recipient[identifiers[0]]
        if generated_at:
            payload['generated_at'] = generated_at
        if self.is_payable(content_type):
            if not payment:
                raise UserError(_(
                    "The Billo type '%s' is payable and needs payment "
                    "details.", content_type))
            if retain:
                raise UserError(_(
                    "The Billo type '%s' cannot be retained — Billo forbids "
                    "retain for payable content.", content_type))
            payment = dict(payment)
            payment.setdefault('payable', True)
            context = {'invoice': {'payment': payment}}
            if invoice_reference:
                context['invoice']['invoice_reference'] = invoice_reference
            payload['context'] = context
        else:
            if payment:
                raise UserError(_(
                    "The Billo type '%s' is not payable and cannot carry "
                    "payment details.", content_type))
            if retain:
                if not self.is_retainable(content_type):
                    raise UserError(_(
                        "The Billo type '%s' cannot be retained.",
                        content_type))
                payload['retain'] = True
                if retention_days:
                    payload['retention_days'] = int(retention_days)
        if extra:
            payload.update(extra)
        return payload
