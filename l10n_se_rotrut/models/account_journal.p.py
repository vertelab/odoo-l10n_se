# -*- coding: utf-8 -*-
# Copyright (C) 2026 Vertel Sverige AB
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

from odoo import api, fields, models


class AccountJournal(models.Model):
    _inherit = 'account.journal'

    is_rotrut = fields.Boolean(
        string='ROT/RUT journal',
        help="Invoices in this journal show the ROT/RUT section.")
    rotrut_workcost_account_id = fields.Many2one(
        'account.account', string='Work cost account', ondelete='restrict',
        domain="[('company_ids', 'in', company_id), ('deprecated', '=', False)]",
        help="Income account for the work cost (BAS 3221 when it exists).")
    rotrut_material_account_id = fields.Many2one(
        'account.account', string='Material account', ondelete='restrict',
        domain="[('company_ids', 'in', company_id), ('deprecated', '=', False)]",
        help="Income account for the material (BAS 3222 when it exists).")
    rotrut_receivable_account_id = fields.Many2one(
        'account.account', string='ROT/RUT receivable account',
        ondelete='restrict',
        domain="[('company_ids', 'in', company_id), ('deprecated', '=', False)]",
        help="Receivable account for the deduction. BAS 1513, "
             "'Kundfordringar – delad faktura'.")

    @api.onchange('is_rotrut')
    def _onchange_is_rotrut(self):
        """Pre-fill the receivable account with 1513 when the company has it.

        Nothing else is touched: no account changes its type, and the
        accounts are never write()n from here.
        """
        if self.is_rotrut and not self.rotrut_receivable_account_id:
            account = self.env['account.account'].search([
                ('code', '=', '1513'),
                ('company_ids', 'in', self.company_id.id),
            ], limit=1)
            if account:
                self.rotrut_receivable_account_id = account
