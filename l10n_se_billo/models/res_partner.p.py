# Copyright 2026 Vertel Sverige AB (https://vertel.se)
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl.html).
"""Recipient matching: the partner's personal identity number from
`partner_ssn`, normalised to `YYYYMMDDnnnn` (Billo's format). The module
never stores a personal identity number of its own.
"""

import logging
import re

from odoo import _, fields, models
from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)

RECIPIENT_STATES = [
    ('none', 'Not checked'),
    ('ok', 'In Billo'),
    ('not_matched', 'Not in Billo'),
]

_SSN_STRIP = re.compile(r'[^0-9]')


class ResPartner(models.Model):
    _inherit = 'res.partner'

    invoice_sending_method = fields.Selection(
        selection_add=[('billo', 'via Billo')],
    )

    billo_recipient_status = fields.Selection(
        RECIPIENT_STATES, string="Billo Recipient", default='none',
        company_dependent=True, copy=False,
        help="The result of the last recipient check against Billo.")
    billo_recipient_identifier = fields.Char(
        string="Billo Identifier", company_dependent=True, copy=False,
        readonly=True,
        help="Which identifier matched: `ssn`, `vat`, `upi` or `passport`.")

    def _billo_has_ssn(self):
        """True when `partner_ssn` is installed and the field has a value."""
        return 'social_sec_nr' in self._fields and bool(
            self.sudo().social_sec_nr)

    def _billo_normalized_ssn(self):
        """Billo wants YYYYMMDDnnnn without a hyphen. The source field is
        never changed — this is a copy."""
        self.ensure_one()
        if not self._billo_has_ssn():
            return False
        digits = _SSN_STRIP.sub('', self.sudo().social_sec_nr or '')
        return digits if len(digits) == 12 else False

    def _billo_identifier(self):
        """Which identifier to use: the ssn (Send & Print, this change).

        UPI/passport/vat are supported by the client but are not selectable
        in Send & Print yet (design: Ej mål).
        """
        self.ensure_one()
        ssn = self._billo_normalized_ssn()
        if ssn:
            return {'ssn': ssn}
        return {}

    def _billo_match(self, connection):
        """Ask Billo whether this partner can receive content.

        Returns the matching identifier dict (or `{}`). The status field is
        updated with the answer.
        """
        self.ensure_one()
        client = self.env['l10n_se_billo.client']
        identifier = self._billo_identifier()
        matched = {}
        if identifier.get('ssn'):
            found = client.match_ssn(connection, [identifier['ssn']])
            if found:
                matched = {'ssn': identifier['ssn']}
        self.sudo().write({
            'billo_recipient_status': 'ok' if matched else 'not_matched',
            'billo_recipient_identifier': (
                list(matched)[0] if matched else False),
        })
        return matched

    def action_billo_check(self):
        """Button: check the partner against Billo's recipient match."""
        for partner in self:
            company = partner.company_id or self.env.company
            connection = company._billo_connection() or \
                self.env.company._billo_connection()
            if not connection:
                raise UserError(_(
                    "No active Billo connection is configured for the "
                    "company."))
            partner._billo_match(connection)
        return True
