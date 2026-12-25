# -*- coding: utf-8 -*-
# Copyright 2026 Vertel Sverige AB (https://vertel.se)
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl.html).
"""Recipient matching: the partner's verified email, or the SSN when
`partner_ssn` is installed. The module never stores a personal identity
number of its own.
"""

import logging
import re

from odoo import api, fields, models, _
from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)

RECIPIENT_STATES = [
    ('none', 'Not checked'),
    ('ok', 'In Kivra'),
    ('not_matched', 'Not in Kivra'),
]

_SSN_STRIP = re.compile(r'[^0-9]')


class ResPartner(models.Model):
    _inherit = 'res.partner'

    invoice_sending_method = fields.Selection(
        selection_add=[('kivra', 'via Kivra')],
    )

    kivra_recipient_status = fields.Selection(
        RECIPIENT_STATES, string="Kivra Recipient", default='none',
        company_dependent=True, copy=False,
        help="The result of the last recipient check against Kivra.")
    kivra_recipient_identifier = fields.Char(
        string="Kivra Identifier", company_dependent=True, copy=False,
        readonly=True,
        help="Which identifier matched: `email` or `ssn`.")

    def _kivra_has_ssn(self):
        """True when `partner_ssn` is installed and the field has a value."""
        return 'social_sec_nr' in self._fields and bool(
            self.sudo().social_sec_nr)

    def _kivra_normalized_ssn(self):
        """Kivra wants YYYYMMDDnnnn without a hyphen. The source field is
        never changed — this is a copy."""
        self.ensure_one()
        if not self._kivra_has_ssn():
            return False
        digits = _SSN_STRIP.sub('', self.sudo().social_sec_nr or '')
        return digits if len(digits) == 12 else False

    def _kivra_identifier(self):
        """Which identifier to use: email first, SSN only when it exists."""
        self.ensure_one()
        if self.email:
            return {'email': self.email}
        ssn = self._kivra_normalized_ssn()
        if ssn:
            return {'ssn': ssn}
        return {}

    def _kivra_match(self, connection):
        """Ask Kivra whether this partner can receive content.

        Returns the matching identifier dict (or `{}`). The status field is
        updated with the answer.
        """
        self.ensure_one()
        client = self.env['l10n_se_kivra.client']
        identifier = self._kivra_identifier()
        matched = {}
        if identifier.get('email'):
            found = client.match_verified_email(
                connection, [identifier['email']])
            if found:
                matched = {'email': identifier['email']}
        elif identifier.get('ssn'):
            found = client.match_ssn(connection, [identifier['ssn']])
            if found:
                matched = {'ssn': identifier['ssn']}
        self.sudo().write({
            'kivra_recipient_status': 'ok' if matched else 'not_matched',
            'kivra_recipient_identifier': (
                list(matched)[0] if matched else False),
        })
        return matched

    def action_kivra_check(self):
        """Button: check the partner against Kivra's recipient match."""
        for partner in self:
            company = partner.company_id or self.env.company
            connection = company._kivra_connection() or \
                self.env.company._kivra_connection()
            if not connection:
                raise UserError(_(
                    "No active Kivra connection is configured for the "
                    "company."))
            partner._kivra_match(connection)
        return True
