# -*- coding: utf-8 -*-
# Copyright (C) 2026 Vertel Sverige AB
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

from odoo import api, fields, models, _
from odoo.exceptions import ValidationError


class AccountMove(models.Model):
    _inherit = 'account.move'

    is_rotrut = fields.Boolean(
        string='ROT/RUT', compute='_compute_is_rotrut', store=True,
        help="True when the invoice is on a ROT/RUT journal and is a sale "
             "document.")
    rotrut_work_lines = fields.One2many(
        'account.move.line', compute='_compute_rotrut_amounts',
        string='ROT/RUT work lines')
    rotrut_amount = fields.Monetary(
        compute='_compute_rotrut_amounts', store=True, currency_field='currency_id',
        string='ROT/RUT deduction')
    rotrut_requested_amount = fields.Monetary(
        currency_field='currency_id', string='Requested amount',
        help="Amount requested from Skatteverket (BegartBelopp).")
    rotrut_paid_amount = fields.Monetary(
        currency_field='currency_id', string='Paid amount',
        help="Amount the customer has paid (BetaltBelopp).")
    rotrut_workcost = fields.Monetary(
        currency_field='currency_id', string='Work cost',
        help="Work cost for the invoice (Arbetskostnad).")
    rotrut_payment_date = fields.Date(
        string='Payment date',
        help="The date the customer paid (Betalningsdatum). Cannot be in "
             "the future.")
    rotrut_property = fields.Char(
        string='Property', help="Fastighetsbeteckning for ROT work.")
    rotrut_property_designation = fields.Char(
        string='Apartment no.', help="LagenhetsNr when the property is a flat.")
    rotrut_brf_orgnr = fields.Char(
        string='Housing association orgnr', help="BrfOrgNr.")
    rotrut_invoice_ref = fields.Char(
        string='ROT/RUT invoice reference',
        help="The FakturaNr sent in the payout request. Set once, then kept "
             "even if the invoice is renamed.")
    rotrut_request_ids = fields.One2many(
        'l10n_se.rotrut.request', 'move_id', string='Payout requests')
    rotrut_request_count = fields.Integer(
        compute='_compute_rotrut_request_count', string='Requests')
    rotrut_underentreprenor = fields.Boolean(
        string='Subcontractor',
        help="Sent as Underentreprenor. Mandatory in schema 1.1.")
    rotrut_bemanningsforetag = fields.Boolean(
        string='Staffing company',
        help="Sent as Bemanningsforetag. Mandatory in schema 1.1.")
    rotrut_approved_amount = fields.Monetary(
        currency_field='currency_id', string='Approved amount',
        help="Amount approved by Skatteverket from the decision file.")
    rotrut_decision_reference = fields.Char(
        string='Decision reference', help="Referensnummer from the decision file.")

    @api.depends('journal_id', 'journal_id.is_rotrut', 'move_type', 'state')
    def _compute_is_rotrut(self):
        for move in self:
            move.is_rotrut = bool(
                move.journal_id.is_rotrut
                and move.move_type in ('out_invoice', 'out_refund')
            )

    @api.depends(
        'invoice_line_ids.rotrut_code_id', 'invoice_line_ids.rotrut_percent',
        'invoice_line_ids.is_material', 'invoice_line_ids.price_subtotal',
        'invoice_line_ids.price_total', 'invoice_line_ids.display_type',
        'invoice_line_ids.is_rotrut_deduction', 'currency_id',
    )
    def _compute_rotrut_amounts(self):
        for move in self:
            work = move.invoice_line_ids.filtered(
                lambda l: l.rotrut_code_id
                and not l.is_material
                and not l.is_rotrut_deduction
                and l.display_type == 'product')
            move.rotrut_work_lines = work
            total = 0.0
            for line in work:
                total += line.price_total * (line.rotrut_percent or 0.0) / 100.0
            move.rotrut_amount = round(total, 2)

    def _compute_rotrut_request_count(self):
        for move in self:
            move.rotrut_request_count = len(move.rotrut_request_ids)

    @api.constrains('rotrut_payment_date')
    def _check_rotrut_payment_date(self):
        today = fields.Date.context_today(self)
        for move in self:
            if move.rotrut_payment_date and move.rotrut_payment_date > today:
                raise ValidationError(_(
                    "The payment date (%(date)s) cannot be in the future.",
                    date=move.rotrut_payment_date,
                ))

    @api.model_create_multi
    def create(self, vals_list):
        moves = super().create(vals_list)
        for move in moves:
            if move.state == 'draft':
                move.with_context(rotrut_syncing=True)._rotrut_sync_deduction_line()
        return moves

    def write(self, vals):
        res = super().write(vals)
        if self.env.context.get('rotrut_syncing'):
            return res
        if any(k.startswith('invoice_line_ids') or k == 'journal_id'
               for k in vals):
            self.with_context(rotrut_syncing=True)._rotrut_sync_deduction_line()
        return res

    def _rotrut_deduction_lines(self):
        self.ensure_one()
        return self.invoice_line_ids.filtered(lambda l: l.is_rotrut_deduction)

    def _rotrut_sync_deduction_line(self):
        """Keep exactly one negative deduction line on the invoice.

        The deduction is a plain invoice line on the journal's receivable
        account (BAS 1513) with no tax. Nothing on the work lines and no
        total field is written.
        """
        for move in self:
            existing = move._rotrut_deduction_lines()
            if not move.is_rotrut or not move.rotrut_amount:
                existing.unlink()
                continue
            if move.state != 'draft':
                continue
            account = move.journal_id.rotrut_receivable_account_id
            if not account:
                account = self.env['account.account'].search([
                    ('code', '=', '1513'),
                    ('company_ids', 'in', move.company_id.id),
                ], limit=1)
            if not account:
                continue
            line = existing[:1]
            vals = {
                'name': _('ROT/RUT deduction'),
                'account_id': account.id,
                'quantity': 1.0,
                'price_unit': -move.rotrut_amount,
                'tax_ids': [(5, 0, 0)],
                'is_rotrut_deduction': True,
            }
            if line:
                line.write(vals)
            else:
                self.env['account.move.line'].create(dict(
                    vals, move_id=move.id, display_type='product'))

    def _rotrut_property_warning(self):
        """A ROT invoice without a property is still allowed (the e-service
        is the judge) but worth warning about."""
        self.ensure_one()
        if not self.is_rotrut or self.rotrut_property:
            return False
        return any(line.rotrut_code_id.type == 'rot'
                   for line in self.rotrut_work_lines)


    def action_view_rotrut_requests(self):
        self.ensure_one()
        action = self.env['ir.actions.act_window']._for_xml_id(
            'l10n_se_rotrut.action_l10n_se_rotrut_request')
        action['domain'] = [('move_id', '=', self.id)]
        action['context'] = {'default_move_id': self.id}
        return action
