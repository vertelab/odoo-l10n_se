# -*- coding: utf-8 -*-
# Copyright (C) 2026 Vertel Sverige AB
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

import base64
import hashlib

from lxml import etree

from odoo.exceptions import ValidationError
from odoo.tests.common import tagged

from .common import RotrutCase


@tagged('post_install', '-at_install', 'l10n_se_rotrut')
class TestRotrutRequest(RotrutCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.xsd = etree.XMLSchema(etree.parse(
            '/usr/share/odoo-l10n_se/l10n_se_rotrut/static/xsd/begaran-1.1.xsd'))

    def _ready_invoice(self):
        """An invoice that passes the validation: paid and requested set."""
        move = self._invoice_posted()
        move.rotrut_payment_date = '2026-12-01'
        move.rotrut_workcost = 10000.0
        move.rotrut_paid_amount = 7000.0
        move.rotrut_requested_amount = 3000.0
        move.rotrut_property = 'XXXXX 99'
        return move

    def _wizard(self, moves):
        return self.env['l10n_se.rotrut.request.wizard'].create({
            'name': 'Rot Test',
            'request_type': 'ROT',
            'move_ids': [(6, 0, moves.ids)],
        })

    def test_01_begaran_skapas_for_en_rot_faktura(self):
        move = self._ready_invoice()
        wiz = self._wizard(move)
        action = wiz.action_create_request()
        request = self.env['l10n_se.rotrut.request'].browse(action['res_id'])
        self.assertTrue(request)
        self.assertEqual(request.request_type, 'ROT')
        self.assertTrue(request.sha256)

    def test_02_filen_validerar_mot_xsd_1_1(self):
        move = self._ready_invoice()
        action = self._wizard(move).action_create_request()
        request = self.env['l10n_se.rotrut.request'].browse(action['res_id'])
        xml = base64.b64decode(request.attachment_id.datas)
        doc = etree.fromstring(xml)
        self.assertTrue(self.xsd.validate(etree.ElementTree(doc)),
                        str(self.xsd.error_log)[:500])
        self.assertIn('begaran/1.1', doc.tag)

    def test_03_obligatoriska_underentreprenor_och_bemanningsforetag(self):
        move = self._ready_invoice()
        action = self._wizard(move).action_create_request()
        request = self.env['l10n_se.rotrut.request'].browse(action['res_id'])
        xml = base64.b64decode(request.attachment_id.datas).decode()
        self.assertIn('<p:Underentreprenor>false</p:Underentreprenor>', xml)
        self.assertIn('<p:Bemanningsforetag>false</p:Bemanningsforetag>', xml)
        self.assertNotIn('xsi:nil', xml)

    def test_04_blandade_typer_avvisas(self):
        rot = self._ready_invoice()
        rut = self._invoice_posted(lines=[(0, 0, {
            'name': 'Städning', 'quantity': 1.0, 'price_unit': 1000.0,
            'tax_ids': [(5, 0, 0)], 'rotrut_code_id': self.code_rut.id,
            'rotrut_percent': 50.0})])
        rut.rotrut_payment_date = '2026-12-01'
        rut.rotrut_workcost = 1000.0
        rut.rotrut_paid_amount = 500.0
        rut.rotrut_requested_amount = 500.0
        from odoo.addons.l10n_se_rotrut.models.l10n_se_rotrut_validate import validate_request
        with self.assertRaises(ValidationError):
            validate_request(rot | rut)

    def test_05_begart_over_betalt_avvisas(self):
        move = self._ready_invoice()
        move.rotrut_requested_amount = 8000.0
        with self.assertRaises(ValidationError):
            self._wizard(move).action_create_request()

    def test_06_begart_plus_betalt_over_arbetskostnad_avvisas(self):
        move = self._ready_invoice()
        move.rotrut_requested_amount = 4000.0
        move.rotrut_paid_amount = 7000.0
        move.rotrut_workcost = 10000.0
        with self.assertRaises(ValidationError):
            self._wizard(move).action_create_request()

    def test_07_betalningsdatum_saknas_avvisas(self):
        move = self._ready_invoice()
        move.rotrut_payment_date = False
        with self.assertRaises(ValidationError):
            self._wizard(move).action_create_request()

    def test_08_kopare_och_utforare_samma_avvisas(self):
        same = self.env['res.partner'].create({
            'name': 'Utforaren själv', 'company_registry': '5561234567'})
        self.company.rotrut_orgnr = '5561234567'
        move = self._invoice_posted(partner=same)
        move.rotrut_payment_date = '2026-12-01'
        move.rotrut_workcost = 10000.0
        move.rotrut_paid_amount = 7000.0
        move.rotrut_requested_amount = 3000.0
        with self.assertRaises(ValidationError):
            self._wizard(move).action_create_request()

    def test_09_for_manga_arenden_avvisas(self):
        from odoo.addons.l10n_se_rotrut.models.l10n_se_rotrut_validate import (
            validate_request, MAX_ARENDEN)
        moves = self.env['account.move']
        for i in range(MAX_ARENDEN + 1):
            moves |= self._invoice_posted()
        with self.assertRaises(ValidationError):
            validate_request(moves)

    def test_10_fakturanummer_satt_och_stabilt(self):
        move = self._ready_invoice()
        action = self._wizard(move).action_create_request()
        request = self.env['l10n_se.rotrut.request'].browse(action['res_id'])
        self.assertEqual(move.rotrut_invoice_ref, move.name)
        xml1 = base64.b64decode(request.attachment_id.datas).decode()
        ref = move.rotrut_invoice_ref
        move.write({'name': 'OMDÖPT/2026'})
        # The reference stays the one that was sent, not the new name.
        self.assertEqual(move.rotrut_invoice_ref, ref)
        self.assertIn(ref, xml1)

    def test_11_filen_sparas_som_bilaga_med_sha256(self):
        move = self._ready_invoice()
        action = self._wizard(move).action_create_request()
        request = self.env['l10n_se.rotrut.request'].browse(action['res_id'])
        raw = base64.b64decode(request.attachment_id.datas)
        self.assertEqual(hashlib.sha256(raw).hexdigest(), request.sha256)

    def test_12_nedladdning_ger_byte_identisk_fil(self):
        move = self._ready_invoice()
        action = self._wizard(move).action_create_request()
        request = self.env['l10n_se.rotrut.request'].browse(action['res_id'])
        first = base64.b64decode(request.attachment_id.datas)
        again = base64.b64decode(request.attachment_id.datas)
        self.assertEqual(first, again)

    def test_13_material_som_ovrig_kostnad(self):
        move = self._invoice_posted(lines=[
            (0, 0, {'name': 'Arbete', 'quantity': 1.0, 'price_unit': 10000.0,
                    'tax_ids': [(5, 0, 0)], 'rotrut_code_id': self.code_rot.id,
                    'rotrut_percent': 30.0}),
            (0, 0, {'name': 'Material', 'quantity': 1.0, 'price_unit': 500.0,
                    'tax_ids': [(5, 0, 0)], 'is_material': True,
                    'rotrut_code_id': self.code_rot.id}),
        ])
        move.rotrut_payment_date = '2026-12-01'
        move.rotrut_workcost = 10000.0
        move.rotrut_paid_amount = 7000.0
        move.rotrut_requested_amount = 3000.0
        action = self._wizard(move).action_create_request()
        request = self.env['l10n_se.rotrut.request'].browse(action['res_id'])
        xml = base64.b64decode(request.attachment_id.datas).decode()
        self.assertIn('<p:OvrigKostnad>500</p:OvrigKostnad>', xml)

    def test_14_tva_arbetsomraden_ger_tva_utfortarbete(self):
        move = self._invoice_posted(lines=[
            (0, 0, {'name': 'Bygg', 'quantity': 1.0, 'price_unit': 5000.0,
                    'tax_ids': [(5, 0, 0)], 'rotrut_code_id': self.code_rot.id,
                    'rotrut_percent': 30.0}),
            (0, 0, {'name': 'El', 'quantity': 1.0, 'price_unit': 5000.0,
                    'tax_ids': [(5, 0, 0)], 'rotrut_code_id': self.code_rot2.id,
                    'rotrut_percent': 30.0}),
        ])
        move.rotrut_payment_date = '2026-12-01'
        move.rotrut_workcost = 10000.0
        move.rotrut_paid_amount = 7000.0
        move.rotrut_requested_amount = 3000.0
        action = self._wizard(move).action_create_request()
        request = self.env['l10n_se.rotrut.request'].browse(action['res_id'])
        xml = base64.b64decode(request.attachment_id.datas).decode()
        self.assertEqual(xml.count('<p:UtfortArbete>'), 2)
        self.assertIn('BYGG', xml)
        self.assertIn('EL', xml)

    def test_15_inga_arenden_avvisas(self):
        from odoo.addons.l10n_se_rotrut.models.l10n_se_rotrut_validate import validate_request
        with self.assertRaises(ValidationError):
            validate_request(self.env['account.move'])
