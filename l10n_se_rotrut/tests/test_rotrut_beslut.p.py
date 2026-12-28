# -*- coding: utf-8 -*-
# Copyright (C) 2026 Vertel Sverige AB
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

import base64
import json

from odoo.exceptions import UserError
from odoo.tests.common import tagged

from .common import RotrutCase


@tagged('post_install', '-at_install', 'l10n_se_rotrut')
class TestRotrutBeslut(RotrutCase):
    def _payload(self, fakturanummer, belopp=3000):
        return json.dumps({
            'version': '1',
            'utforare': '165519991234',
            'beslut': [{
                'namn': 'Mitt beslut',
                'referensnummer': '20180000001',
                'arenden': [{
                    'personnummer': '191212121212',
                    'fakturanummer': fakturanummer,
                    'godkantBelopp': belopp,
                }],
            }],
        }).encode('utf-8')

    def _wizard(self, data):
        return self.env['l10n_se.rotrut.beslut.import'].create({
            'data_file': base64.b64encode(data),
            'filename': 'beslut.json',
        })

    def test_01_godkant_belopp_hamnar_pa_fakturan(self):
        move = self._invoice()
        move.rotrut_invoice_ref = 'ROT/2026/0001'
        wiz = self._wizard(self._payload('ROT/2026/0001', 2500))
        wiz.action_import()
        move.invalidate_recordset()
        self.assertEqual(move.rotrut_approved_amount, 2500.0)
        self.assertEqual(move.rotrut_decision_reference, '20180000001')

    def test_02_okant_fakturanummer_rapporteras(self):
        wiz = self._wizard(self._payload('FINNS-INTE-99', 100))
        action = wiz.action_import()
        message = action['params']['message']
        self.assertIn('FINNS-INTE-99', message)

    def test_03_ogiltig_fil_utan_version_avvisas(self):
        bad = json.dumps({'utforare': '1', 'beslut': []}).encode()
        with self.assertRaises(UserError):
            self._wizard(bad).action_import()

    def test_04_ogiltig_fil_utan_utforare_avvisas(self):
        bad = json.dumps({'version': '1', 'beslut': []}).encode()
        with self.assertRaises(UserError):
            self._wizard(bad).action_import()

    def test_05_ogiltig_fil_utan_beslut_avvisas(self):
        bad = json.dumps({'version': '1', 'utforare': '1'}).encode()
        with self.assertRaises(UserError):
            self._wizard(bad).action_import()

    def test_06_trasig_json_avvisas(self):
        with self.assertRaises(UserError):
            self._wizard(b'{inte json').action_import()

    def test_07_okand_faktura_skapas_inte(self):
        before = self.env['account.move'].search_count([])
        self._wizard(self._payload('OKAND-1', 50)).action_import()
        self.assertEqual(self.env['account.move'].search_count([]), before)

    def test_08_matchar_pa_rotrut_invoice_ref(self):
        move = self._invoice()
        move.rotrut_invoice_ref = 'ROT/2026/0042'
        self._wizard(self._payload('ROT/2026/0042', 1500)).action_import()
        move.invalidate_recordset()
        self.assertEqual(move.rotrut_approved_amount, 1500.0)
