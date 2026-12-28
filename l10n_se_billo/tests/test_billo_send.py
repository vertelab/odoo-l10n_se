# Copyright 2026 Vertel Sverige AB (https://vertel.se)
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl.html).
"""Tasks 5.1–5.4 and 4.6: the sending method in Send & Print."""

import json
from datetime import timedelta
from unittest.mock import patch

from odoo import fields
from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged


class FakeResponse:
    def __init__(self, status_code=201, json_data=None, headers=None):
        self.status_code = status_code
        self._json = json_data or {}
        self.headers = headers or {}
        self.content = b'{}'
        self.text = str(json_data)

    def json(self):
        return self._json


@tagged('post_install', '-at_install')
class TestBilloSend(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env = cls.env(context=dict(cls.env.context, tracking_disable=True))
        cls.company = cls.env.company
        cls.connection = cls.env['l10n_se_billo.connection'].create({
            'company_id': cls.company.id, 'environment': 'sandbox',
            'client_id': 'cid', 'client_secret': 'secret',
            'tenant_key': 'abcdef01-2345-6789-abcd-ef0123456789',
            'payment_method': '1', 'account': '123-4567'})
        cls.partner = cls.env['res.partner'].create({
            'name': 'Billo Customer', 'is_company': False,
            'company_id': cls.company.id})
        cls.journal = cls.env['account.journal'].search([
            ('type', '=', 'sale'), ('company_id', '=', cls.company.id)],
            limit=1)
        if not cls.journal:
            cls.journal = cls.env['account.journal'].create({
                'name': 'Billo Sales', 'code': 'BILS', 'type': 'sale',
                'company_id': cls.company.id})
        cls.send = cls.env['account.move.send']

    def _sek(self):
        sek = self.env.ref('base.SEK')
        sek.active = True
        return sek

    def _income_account(self):
        account = self.env['account.account'].search([
            ('account_type', '=', 'income'),
            ('company_ids', 'in', [self.company.id])], limit=1)
        if not account:
            account = self.env['account.account'].create({
                'name': 'Billo Income', 'code': '3998',
                'account_type': 'income',
                'company_ids': [(6, 0, [self.company.id])]})
        return account

    def _invoice(self, **kw):
        vals = {
            'move_type': 'out_invoice', 'partner_id': self.partner.id,
            'journal_id': self.journal.id,
            'currency_id': self._sek().id,
            'invoice_line_ids': [(0, 0, {
                'name': 'Test', 'quantity': 1, 'price_unit': 100.0,
                'account_id': self._income_account().id})],
        }
        vals.update(kw)
        invoice = self.env['account.move'].with_company(
            self.company).create(vals)
        invoice.action_post()
        return invoice

    # ── 5.1 the selection ─────────────────────────────────────────────

    def test_01_billo_is_a_sending_method(self):
        methods = dict(
            self.env['res.partner']._fields[
                'invoice_sending_method'].selection)
        self.assertIn('billo', methods)
        self.partner.invoice_sending_method = 'billo'
        self.assertEqual(self.partner.invoice_sending_method, 'billo')

    # ── 5.2 applicability ─────────────────────────────────────────────

    def test_02_company_without_a_connection_is_not_applicable(self):
        other = self.env['res.company'].create({'name': 'No Billo Co'})
        self.assertFalse(self.send._is_applicable_to_company('billo', other))
        self.assertTrue(self.send._is_applicable_to_company(
            'billo', self.company))

    def test_03_application_requires_an_active_connection(self):
        self.connection.active = False
        self.assertFalse(self.send._is_applicable_to_company(
            'billo', self.company))
        self.connection.active = True

    def test_04_a_company_partner_is_not_applicable(self):
        company_partner = self.env['res.partner'].create({
            'name': 'Company Partner', 'is_company': True})
        invoice = self._invoice(partner_id=company_partner.id)
        self.assertFalse(self.send._is_applicable_to_move('billo', invoice))

    def test_05_without_identifier_it_is_not_applicable(self):
        """No ssn field (or no ssn value) means Billo is not applicable."""
        if 'social_sec_nr' in self.partner._fields:
            self.skipTest("partner_ssn is installed; ssn is present")
        invoice = self._invoice()
        self.assertFalse(self.send._is_applicable_to_move('billo', invoice))

    def test_06_non_sek_is_not_applicable(self):
        eur = self.env.ref('base.EUR')
        eur.active = True
        invoice = self._invoice(currency_id=eur.id)
        self.assertFalse(self.send._is_applicable_to_move('billo', invoice))

    def test_07_alerts_explain_why(self):
        eur = self.env.ref('base.EUR')
        eur.active = True
        invoice = self._invoice(currency_id=eur.id)
        moves_data = {invoice: {
            'sending_methods': ['billo'], 'invoice_edi_format': False}}
        alerts = self.send._get_alerts(invoice, moves_data)
        self.assertIn('billo_not_sek', alerts)

    # ── 5.3 the send ──────────────────────────────────────────────────

    def _requests(self, content_response=None):
        def request(method, url, **kwargs):
            if 'connect/token' in url:
                return FakeResponse(200, {
                    'access_token': 'tok-1', 'expires_in': 28800})
            if '/usermatch' in url:
                data = json.loads(kwargs.get('data') or '{}')
                return FakeResponse(200, {'ssns': data.get('ssns') or []})
            return content_response or FakeResponse(
                201, {}, {'billo-objkey': 'deadbeef'})
        return request

    def _post_content(self, invoice, content_response=None):
        invoice_data = {
            'sending_methods': ['billo'],
            'pdf_attachment_values': {
                'name': '%s.pdf' % invoice.name, 'raw': b'%PDF-1.4 test',
                'mimetype': 'application/pdf'},
        }
        return self.send._call_web_service_after_invoice_pdf_render(
            {invoice: invoice_data})

    def test_08_send_creates_a_sent_delivery(self):
        if 'social_sec_nr' not in self.partner._fields:
            self.skipTest("partner_ssn is not installed")
        self.partner.sudo().social_sec_nr = '1912121212'
        invoice = self._invoice()
        with patch('requests.request', side_effect=self._requests()):
            self._post_content(invoice)
        delivery = invoice.billo_delivery_ids[:1]
        self.assertEqual(delivery.state, 'sent')
        self.assertEqual(delivery.object_key, 'deadbeef')
        self.assertEqual(delivery.message_type, 'invoice')
        self.assertEqual(delivery.environment, 'sandbox')
        self.assertEqual(invoice.billo_delivery_state, 'sent')

    def test_09_payload_carries_the_ocr_reference(self):
        if 'social_sec_nr' not in self.partner._fields:
            self.skipTest("partner_ssn is not installed")
        self.partner.sudo().social_sec_nr = '1912121212'
        invoice = self._invoice()
        self.assertTrue(invoice.ocr_number)
        with patch('requests.request', side_effect=self._requests()):
            self._post_content(invoice)
        payload = json.loads(invoice.billo_delivery_ids[:1].payload_json)
        payment = payload['context']['invoice']['payment']
        self.assertEqual(payment['type'], 'SE_OCR')
        self.assertEqual(payment['reference'], invoice.ocr_number)
        self.assertEqual(payment['currency'], 'SEK')

    def test_10_error_is_recorded(self):
        if 'social_sec_nr' not in self.partner._fields:
            self.skipTest("partner_ssn is not installed")
        self.partner.sudo().social_sec_nr = '1912121212'
        invoice = self._invoice()
        with patch('requests.request', side_effect=self._requests(
                content_response=FakeResponse(
                    400, {'code': 40105,
                          'short_message': 'recipient not available'}))):
            self._post_content(invoice)
        delivery = invoice.billo_delivery_ids[:1]
        self.assertEqual(delivery.state, 'error')
        self.assertEqual(delivery.error_code, '40105')

    def test_11_an_already_sent_invoice_is_not_sent_again(self):
        if 'social_sec_nr' not in self.partner._fields:
            self.skipTest("partner_ssn is not installed")
        self.partner.sudo().social_sec_nr = '1912121212'
        invoice = self._invoice()
        with patch('requests.request', side_effect=self._requests()):
            self._post_content(invoice)
        with patch('requests.request', side_effect=self._requests()) as mock:
            self._post_content(invoice)
        self.assertEqual(mock.call_count, 0)
        self.assertEqual(len(invoice.billo_delivery_ids), 1)

    def test_12_no_silent_fallback_to_email(self):
        """A failed Billo send leaves the invoice unsent and the method
        alone — it never writes another sending method."""
        if 'social_sec_nr' not in self.partner._fields:
            self.skipTest("partner_ssn is not installed")
        self.partner.sudo().social_sec_nr = '1912121212'
        self.partner.invoice_sending_method = 'billo'
        invoice = self._invoice()
        with patch('requests.request', side_effect=self._requests(
                content_response=FakeResponse(
                    400, {'code': 40105,
                          'short_message': 'recipient not available'}))):
            self._post_content(invoice)
        self.assertEqual(self.partner.invoice_sending_method, 'billo')
        self.assertNotEqual(invoice.billo_delivery_state, 'sent')
        self.assertFalse(invoice.billo_object_key)

    # ── 4.4 stable payload on retry ───────────────────────────────────

    def test_13_retry_keeps_the_payload_hash(self):
        Delivery = self.env['l10n_se_billo.delivery']
        payload = {'subject': 'Invoice 1', 'ssn': '191212121212'}
        payload_json = json.dumps(payload)
        delivery = Delivery.create({
            'connection_id': self.connection.id,
            'payload_json': payload_json,
            'payload_hash': Delivery.make_hash(payload_json),
            'state': 'error'})
        self.assertEqual(delivery._sending_payload(), payload_json)
        changed = json.dumps({'subject': 'Invoice 1 changed'})
        self.assertNotEqual(Delivery.make_hash(changed),
                            delivery.payload_hash)

    # ── 4.6 rate limit ────────────────────────────────────────────────

    def test_14_rate_limit_blocks_the_51st_content_in_a_minute(self):
        Delivery = self.env['l10n_se_billo.delivery']
        now = fields.Datetime.now()
        Delivery.create({
            'connection_id': self.connection.id,
            'partner_id': self.partner.id,
            'state': 'sent',
            'sent_at': now - timedelta(seconds=10),
        })
        with self.assertRaises(UserError):
            Delivery._check_rate_limit(self.partner, limit=0)
        self.assertTrue(
            Delivery._check_rate_limit(self.partner, limit=50))
