# -*- coding: utf-8 -*-
# Copyright (C) 2026 Vertel Sverige AB
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

from odoo.exceptions import ValidationError
from odoo.tests.common import tagged

from .common import RotrutCase


@tagged('post_install', '-at_install', 'l10n_se_rotrut')
class TestRotrutInvoice(RotrutCase):
    def test_01_rotavdrag_3000_pa_10000(self):
        move = self._invoice()
        self.assertEqual(move.rotrut_amount, 3000.0)

    def test_02_avdragsraden_ligger_pa_1513(self):
        move = self._invoice()
        self.journal.write({'is_rotrut': True,
                            'rotrut_receivable_account_id': self.a1513.id})
        move.write({'invoice_line_ids': [(0, 0, {
            'name': 'Arbete 2', 'quantity': 1.0, 'price_unit': 1000.0,
            'tax_ids': [(5, 0, 0)], 'rotrut_code_id': self.code_rot.id,
            'rotrut_percent': 30.0})]})
        deduction = move.invoice_line_ids.filtered('is_rotrut_deduction')
        self.assertEqual(len(deduction), 1)
        self.assertEqual(deduction.account_id, self.a1513)
        self.assertEqual(deduction.price_unit, -3300.0)

    def test_03_avdragsraden_dubbleras_inte(self):
        move = self._invoice()
        for i in range(3):
            move.write({'invoice_line_ids': [(0, 0, {
                'name': 'Arbete %s' % i, 'quantity': 1.0, 'price_unit': 1.0,
                'tax_ids': [(5, 0, 0)], 'rotrut_code_id': self.code_rot.id,
                'rotrut_percent': 30.0})]})
        deduction = move.invoice_line_ids.filtered('is_rotrut_deduction')
        self.assertEqual(len(deduction), 1)

    def test_04_kundfordran_minskar_med_avdraget(self):
        move = self._invoice()
        self.assertEqual(move.amount_total, 7000.0)

    def test_05_arbetsraden_ar_intakt(self):
        move = self._invoice()
        work = move.invoice_line_ids.filtered(
            lambda l: l.rotrut_code_id and not l.is_material)
        self.assertEqual(work.price_unit, 10000.0)
        self.assertTrue(work.account_id.account_type == 'income')

    def test_06_betalningsdatum_i_framtiden_avvisas(self):
        move = self._invoice()
        with self.assertRaises(ValidationError):
            move.rotrut_payment_date = '2999-01-01'

    def test_07_betalningsdatum_idag_ar_ok(self):
        import datetime
        move = self._invoice()
        move.rotrut_payment_date = datetime.date.today()
        self.assertEqual(move.rotrut_payment_date, datetime.date.today())

    def test_08_fastighet_saknas_ger_varning_inte_fel(self):
        move = self._invoice()
        self.assertFalse(move.rotrut_property)
        self.assertTrue(move._rotrut_property_warning())

    def test_09_vanlig_journal_ger_inget_rotrut(self):
        other = self.env['account.journal'].search([
            ('company_id', '=', self.company.id), ('type', '=', 'sale'),
            ('is_rotrut', '=', False)], limit=1)
        if not other:
            other = self.env['account.journal'].create({
                'name': 'Vanlig försäljning', 'type': 'sale',
                'company_id': self.company.id,
                'code': 'VFS'})
        move = self.env['account.move'].with_company(self.company).create({
            'move_type': 'out_invoice',
            'partner_id': self.partner.id,
            'journal_id': other.id,
            'invoice_date': '2026-12-01',
            'invoice_line_ids': [(0, 0, {
                'name': 'Arbete', 'quantity': 1.0, 'price_unit': 10000.0,
                'tax_ids': [(5, 0, 0)]})],
        })
        self.assertFalse(move.is_rotrut)
        self.assertFalse(move.rotrut_amount)

    def test_10_avdragsraden_ar_ingen_arbetsrad(self):
        move = self._invoice()
        work = move.rotrut_work_lines
        deduction = move.invoice_line_ids.filtered('is_rotrut_deduction')
        self.assertFalse(deduction & work)
