# -*- coding: utf-8 -*-
# Copyright (C) 2026 Vertel Sverige AB
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

from odoo.exceptions import ValidationError
from odoo.tests.common import tagged

from .common import RotrutCase


@tagged('post_install', '-at_install', 'l10n_se_rotrut')
class TestRotrutLine(RotrutCase):
    def test_01_rad_sparar_kod_och_procent(self):
        move = self._invoice()
        line = move.invoice_line_ids.filtered(lambda l: l.rotrut_code_id)
        self.assertEqual(line.rotrut_code_id.skv_code, 'BYGG')
        self.assertEqual(line.rotrut_percent, 30.0)

    def test_02_rotkod_satter_30_procent(self):
        line = self.env['account.move.line'].new({
            'name': 'x', 'rotrut_code_id': self.code_rot.id})
        line._onchange_rotrut_code()
        self.assertEqual(line.rotrut_percent, self.company.rotrut_rot_percent)

    def test_03_rutkod_satter_50_procent(self):
        line = self.env['account.move.line'].new({
            'name': 'x', 'rotrut_code_id': self.code_rut.id})
        line._onchange_rotrut_code()
        self.assertEqual(line.rotrut_percent, self.company.rotrut_rut_percent)

    def test_04_material_satter_0_procent(self):
        line = self.env['account.move.line'].new({
            'name': 'x', 'rotrut_code_id': self.code_rot.id,
            'is_material': True})
        line._onchange_rotrut_code()
        self.assertEqual(line.rotrut_percent, 0.0)

    def test_05_material_utan_kod_avvisas(self):
        with self.assertRaises(ValidationError):
            self._invoice(lines=[(0, 0, {
                'name': 'Material', 'quantity': 1.0, 'price_unit': 500.0,
                'tax_ids': [(5, 0, 0)], 'is_material': True})])

    def test_06_material_med_kod_ar_tillaten(self):
        move = self._invoice(lines=[(0, 0, {
            'name': 'Material', 'quantity': 1.0, 'price_unit': 500.0,
            'tax_ids': [(5, 0, 0)], 'is_material': True,
            'rotrut_code_id': self.code_rot.id})])
        line = move.invoice_line_ids.filtered(lambda l: l.is_material)
        self.assertTrue(line)
        self.assertEqual(line.rotrut_percent, 0.0)
