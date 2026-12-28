# -*- coding: utf-8 -*-
# Copyright (C) 2026 Vertel Sverige AB
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).
"""Shared setup: a Swedish company with the 1513 account and a ROT/RUT journal."""

import datetime

from odoo.tests.common import TransactionCase


class RotrutCase(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.country = cls.env.ref('base.se')
        cls.company = cls.env['res.company'].create({
            'name': 'ROT/RUT Test AB %s' % datetime.datetime.now().strftime('%H%M%S%f'),
            'country_id': cls.country.id,
        })
        cls.chart = cls.env['account.chart.template'].with_company(cls.company)
        cls.chart.try_loading('se', cls.company)
        cls.chart.try_loading('extended_se_K2', cls.company)
        cls.company.account_fiscal_country_id = cls.country
        cls.env.company = cls.company  # declared on the class

        cls.account = cls.env['account.account'].with_company(cls.company)
        cls.a1513 = cls.account.search([
            ('code', '=', '1513'), ('company_ids', 'in', cls.company.ids)], limit=1)
        cls.a3221 = cls.account.search([
            ('code', '=', '3221'), ('company_ids', 'in', cls.company.ids)], limit=1)
        cls.journal = cls.env['account.journal'].search([
            ('company_id', '=', cls.company.id), ('type', '=', 'sale')], limit=1)
        cls.journal.write({
            'is_rotrut': True,
            'rotrut_receivable_account_id': cls.a1513.id,
            'rotrut_workcost_account_id': cls.a3221.id if cls.a3221 else False,
        })
        cls.code_rot = cls.env['l10n_se.rotrut.code'].search(
            [('skv_code', '=', 'BYGG')], limit=1)
        cls.code_rot2 = cls.env['l10n_se.rotrut.code'].search(
            [('skv_code', '=', 'EL')], limit=1)
        cls.code_rut = cls.env['l10n_se.rotrut.code'].search(
            [('skv_code', '=', 'STADNING')], limit=1)
        partner_vals = {'name': 'ROT kund', 'is_company': False}
        if 'social_sec_nr' in cls.env['res.partner']._fields:
            partner_vals['social_sec_nr'] = '19800101-1234'
        cls.partner = cls.env['res.partner'].create(partner_vals)
        cls.company.rotrut_orgnr = '5561234567'

    def _post(self, move):
        move.action_post()
        return move

    def _invoice_posted(self, lines=None, partner=None):
        """An invoice that is posted — a payout request needs the number."""
        move = self._invoice(lines=lines, partner=partner)
        move.action_post()
        return move

    def _invoice(self, lines=None, partner=None):
        vals = {
            'move_type': 'out_invoice',
            'partner_id': (partner or self.partner).id,
            'journal_id': self.journal.id,
            'invoice_date': '2026-12-01',
            'invoice_line_ids': lines or [(0, 0, {
                'name': 'Arbete', 'quantity': 1.0, 'price_unit': 10000.0,
                'tax_ids': [(5, 0, 0)],
                'rotrut_code_id': self.code_rot.id,
                'rotrut_percent': 30.0,
            })],
        }
        return self.env['account.move'].with_company(self.company).create(vals)
