# Copyright 2026 Vertel Sverige AB (https://vertel.se)
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl.html).
"""The invoice's e-faktura deliveries and the queue (task 6.4)."""

import logging

from odoo import _, api, fields, models
from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)


class AccountMove(models.Model):
    _inherit = 'account.move'

    efaktura_delivery_ids = fields.One2many(
        'l10n_se_efaktura.delivery', 'move_id', string="e-faktura Deliveries")
    efaktura_delivery_count = fields.Integer(
        string="e-faktura Deliveries Count",
        compute='_compute_efaktura_delivery')
    efaktura_delivery_state = fields.Selection(
        string="e-faktura Status",
        selection=[('queued', 'Queued'), ('sent', 'Sent'),
                   ('delivered', 'Delivered'), ('rejected', 'Rejected'),
                   ('printed', 'Printed')],
        compute='_compute_efaktura_delivery', store=True,
        help="The last e-faktura delivery of this invoice.")

    @api.depends('efaktura_delivery_ids.status')
    def _compute_efaktura_delivery(self):
        for move in self:
            delivery = move.efaktura_delivery_ids.sorted(
                lambda d: d.id, reverse=True)[:1]
            move.efaktura_delivery_count = len(move.efaktura_delivery_ids)
            move.efaktura_delivery_state = delivery.status if delivery else False

    def _efaktura_delivery(self):
        """The delivery that blocks a new one, or an empty recordset."""
        self.ensure_one()
        return self.env['l10n_se_efaktura.delivery'].search([
            ('move_id', '=', self.id),
            ('status', '!=', 'rejected'),
        ], limit=1)

    def _efaktura_queue(self, connection):
        """Put the invoice in the queue with status `queued` (task 6.4)."""
        self.ensure_one()
        if self._efaktura_delivery():
            # Task 6.5: the same invoice is never in two files.
            return self._efaktura_delivery()
        return self.env['l10n_se_efaktura.delivery'].create({
            'move_id': self.id,
            'connection_id': connection.id,
            'status': 'queued',
            'document_type': self.env['l10n_se_efaktura.builder']
                .document_type(self),
        })

    def action_efaktura_deliveries(self):
        """The stat button: the deliveries of this invoice."""
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'res_model': 'l10n_se_efaktura.delivery',
            'view_mode': 'list,form',
            'domain': [('move_id', '=', self.id)],
            'context': {'default_move_id': self.id},
            'name': _("e-faktura Deliveries"),
        }
