# -*- coding: utf-8 -*-
# Copyright (C) 2026 Vertel Sverige AB
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

from odoo.tests.common import TransactionCase, tagged


@tagged('post_install', '-at_install', 'l10n_se_rotrut')
class TestRotrutCode(TransactionCase):
    def test_01_katalog_har_23_koder(self):
        codes = self.env['l10n_se.rotrut.code']
        self.assertEqual(codes.search_count([('type', '=', 'rot')]), 7)
        self.assertEqual(codes.search_count([('type', '=', 'rut')]), 13)
        self.assertEqual(codes.search_count([('type', '=', 'gron_teknik')]), 3)

    def test_02_bygg_ar_en_rotkod(self):
        bygg = self.env['l10n_se.rotrut.code'].search(
            [('skv_code', '=', 'BYGG')], limit=1)
        self.assertTrue(bygg)
        self.assertEqual(bygg.type, 'rot')
        self.assertEqual(bygg.default_percent, 30.0)
        self.assertEqual(bygg.request_type, 'ROT')

    def test_03_stadning_ar_en_rutkod(self):
        stadning = self.env['l10n_se.rotrut.code'].search(
            [('skv_code', '=', 'STADNING')], limit=1)
        self.assertTrue(stadning)
        self.assertEqual(stadning.type, 'rut')
        self.assertEqual(stadning.request_type, 'RUT')

    def test_04_alla_koder_har_skv_kod(self):
        for code in self.env['l10n_se.rotrut.code'].search([]):
            self.assertEqual(code.skv_code, code.skv_code.upper())
            self.assertTrue(code.skv_code)

    def test_05_bolagets_procentsatser_ar_30_och_50(self):
        company = self.env['res.company'].create({'name': 'Percent AB'})
        self.assertEqual(company.rotrut_rot_percent, 30.0)
        self.assertEqual(company.rotrut_rut_percent, 50.0)

    def test_06_procenten_kan_andras(self):
        company = self.env['res.company'].create({'name': 'Percent 35 AB'})
        company.rotrut_rot_percent = 35.0
        self.assertEqual(company.rotrut_rot_percent, 35.0)

    def test_07_request_type_foljer_typ(self):
        gron = self.env['l10n_se.rotrut.code'].search(
            [('type', '=', 'gron_teknik')], limit=1)
        self.assertEqual(gron.request_type, 'GRON_TEKNIK')
