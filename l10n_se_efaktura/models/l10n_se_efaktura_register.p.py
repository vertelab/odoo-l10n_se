# Copyright 2026 Vertel Sverige AB (https://vertel.se)
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl.html).
"""The own notification register and the CAR adapter.

Design D6 and task 2.4/2.5. The register is a list of rows: one per
(person number, company) with a state `notified` or `removed`. Importing
an import file writes rows, and the partner lookup reads them. No lookup
makes a network call unless the CAR adapter is configured.
"""

import logging

from odoo import _, api, fields, models
from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)

NOTIFICATION_STATES = [
    ('notified', 'Notified'),
    ('removed', 'Removed'),
]


class L10nSeEfakturaNotification(models.Model):
    """One row in the company's own notification register."""

    _name = 'l10n_se_efaktura.notification'
    _description = 'e-faktura Notification Register Row'
    _order = 'id desc'

    company_id = fields.Many2one(
        'res.company', string="Company", required=True, index=True,
        default=lambda self: self.env.company, ondelete='cascade')
    partner_id = fields.Many2one(
        'res.partner', string="Recipient", index=True, ondelete='cascade')
    personnummer = fields.Char(
        string="Personal Identity Number", index=True, size=12,
        help="12 digits (CCYYMMDDnnnn). Identifies the row before the "
             "partner is known.")
    state = fields.Selection(
        NOTIFICATION_STATES, string="State", default='notified',
        required=True, index=True)
    bank_id = fields.Char(
        string="Bank Identity",
        help="The bank identity the row was registered with.")
    bank_code = fields.Char(string="Bank Code")
    source = fields.Selection(
        [('import', 'Import file'), ('manual', 'Manual')],
        string="Source", default='import')
    reference = fields.Char(
        string="Reference",
        help="The payer number (betalarnummer) used for a removal.")

    _sql_constraints = [
        ('partner_company_uniq', 'UNIQUE(partner_id, company_id)',
         'One row per recipient and company.'),
    ]

    @api.model
    def _import_row(self, company, personnummer, bank_id=None, bank_code=None,
                    state='notified', partner=None, source='import',
                    reference=None):
        """Write one imported row and link it to the partner when known."""
        personnummer = (personnummer or '').strip()[:12]
        partner = partner or self.env['res.partner'].search([
            ('efaktura_personnummer', '=', personnummer),
        ], limit=1) if personnummer else partner
        domain = [('company_id', '=', company.id)]
        if personnummer:
            domain.append(('personnummer', '=', personnummer))
        elif partner:
            domain.append(('partner_id', '=', partner.id))
        else:
            return self.browse()
        existing = self.search(domain, limit=1)
        values = {
            'company_id': company.id,
            'partner_id': partner.id if partner else False,
            'personnummer': personnummer,
            'state': state,
            'bank_id': bank_id,
            'bank_code': bank_code,
            'source': source,
            'reference': reference,
        }
        if existing:
            existing.write(values)
            return existing
        return self.create(values)


class L10nSeEfakturaRegister(models.AbstractModel):
    _name = 'l10n_se_efaktura.register'
    _description = 'e-faktura Address Register (CAR adapter)'

    @api.model
    def lookup(self, connection, partner):
        """Ask the register about one partner.

        Task 2.4: an unconfigured adapter makes no call at all and says
        so — the outcome is `okänt`, never an assumed `ja`.
        """
        if not connection.car_active:
            _logger.info(
                "e-faktura: CAR is not configured on %s; no call made.",
                connection.display_name)
            return 'okant'
        try:
            return connection._efaktura_car_lookup(partner) or 'okant'
        except Exception:  # noqa: BLE001 - a lookup never blocks a send
            _logger.exception(
                "e-faktura: CAR lookup failed for %s", partner.display_name)
            return 'okant'
