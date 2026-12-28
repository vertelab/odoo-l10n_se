# Copyright 2026 Vertel Sverige AB (https://vertel.se)
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl.html).

from odoo import fields, models


class ResCompany(models.Model):
    _inherit = 'res.company'

    billo_connection_ids = fields.One2many(
        'l10n_se_billo.connection', 'company_id',
        string="Billo Connections")

    def _billo_connection(self, environment=False):
        """The active connection of the company (for the environment)."""
        self.ensure_one()
        domain = [('company_id', '=', self.id), ('active', '=', True)]
        if environment:
            domain.append(('environment', '=', environment))
        return self.env['l10n_se_billo.connection'].search(
            domain, order='environment desc, id', limit=1)

    def _billo_has_connection(self):
        self.ensure_one()
        return bool(self._billo_connection())
