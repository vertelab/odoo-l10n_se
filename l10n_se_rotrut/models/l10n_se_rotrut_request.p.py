# -*- coding: utf-8 -*-
# Copyright (C) 2026 Vertel Sverige AB
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

from odoo import fields, models


class L10nSeRotrutRequest(models.Model):
    _name = 'l10n_se.rotrut.request'
    _description = 'ROT/RUT payout request'
    _order = 'create_date desc'

    name = fields.Char(required=True)
    move_id = fields.Many2one('account.move', string='Invoice', ondelete='cascade',
                              index=True)
    company_id = fields.Many2one('res.company', required=True,
                                 default=lambda self: self.env.company)
    request_type = fields.Selection(
        [('ROT', 'ROT'), ('RUT', 'RUT'), ('GRON_TEKNIK', 'Green technology')],
        required=True)
    filename = fields.Char()
    attachment_id = fields.Many2one('ir.attachment', ondelete='restrict')
    sha256 = fields.Char()
    state = fields.Selection([('active', 'Active'), ('superseded', 'Superseded')],
                             default='active')
