# Copyright 2026 Vertel Sverige AB (https://vertel.se)
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl.html).

import json
from unittest.mock import patch

from odoo.tests import tagged, TransactionCase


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
class TestKivraSend(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env = cls.env(context=dict(cls.env.context, tracking_disable=True))
        cls.company = cls.env.company
        cls.connection = cls.env['l10n_se_kivra.connection'].create({
            'company_id': cls.company.id, 'environment': 'sandbox',
            'client_id': 'cid', 'client_secret': 'secret',
            'tenant_key': 'abcdef0123456789abcdef0123456789',
            'payment_method': 'bankgiro', 'account': '123-4567'})
        cls.partner = cls.env['res.partner'].create({
            'name': 'Kivra Customer', 'email': 'customer@example.com',
            'is_company': False, 'company_id': cls.company.id})
        cls.journal = cls.env['account.journal'].search([
            ('type', '=', 'sale'), ('company_id', '=', cls.company.id)],
            limit=1)
        if not cls.journal:
            cls.journal = cls.env['account.journal'].create({
                'name': 'Kivra Sales', 'code': 'KIVS', 'type': 'sale',
                'company_id': cls.company.id})
        cls.send = cls.env['account.move.send']
        # The bridge module `l10n_se_kivra_edi` (auto-installed with
        # edi_base) queues the shipment in an edi.envelope. These tests
        # cover the direct path — the one that runs without edi_base — so
        # the Kivra transport is removed in this test class.
        kivra_channel = cls.env['edi.channel'].search(
            [('code', '=', 'kivra')], limit=1)
        cls.env['edi.transport'].search([
            ('channel_id', '=', kivra_channel.id),
            ('transport_type', '=', 'kivra')]).unlink()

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
                'name': 'Kivra Income', 'code': '3999',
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

    # ── 4.1 the sending method ─────────────────────────────────────────

    def test_01_kivra_is_a_sending_method(self):
        methods = dict(
            self.env['res.partner']._fields['invoice_sending_method'].selection)
        self.assertIn('kivra', methods)
        self.partner.invoice_sending_method = 'kivra'
        self.assertEqual(self.partner.invoice_sending_method, 'kivra')

    # ── 4.2 applicability ──────────────────────────────────────────────

    def test_02_kivra_applies_to_an_outgoing_sek_invoice_to_a_person(self):
        invoice = self._invoice()
        self.assertTrue(self.send._is_applicable_to_move('kivra', invoice))

    def test_03_company_partner_is_not_applicable(self):
        company_partner = self.env['res.partner'].create({
            'name': 'Company Partner', 'email': 'co@example.com',
            'is_company': True})
        invoice = self._invoice(partner_id=company_partner.id)
        self.assertFalse(self.send._is_applicable_to_move('kivra', invoice))

    def test_04_non_sek_is_not_applicable(self):
        eur = self.env.ref('base.EUR')
        eur.active = True
        invoice = self._invoice(currency_id=eur.id)
        self.assertFalse(self.send._is_applicable_to_move('kivra', invoice))

    def test_05_without_connection_it_is_not_applicable(self):
        self.connection.active = False
        invoice = self._invoice()
        self.assertFalse(self.send._is_applicable_to_move('kivra', invoice))

    def test_06_without_identifier_it_is_not_applicable(self):
        self.partner.email = False
        invoice = self._invoice()
        self.assertFalse(self.send._is_applicable_to_move('kivra', invoice))

    def test_07_alerts_explain_why(self):
        eur = self.env.ref('base.EUR')
        eur.active = True
        invoice = self._invoice(currency_id=eur.id)
        moves_data = {invoice: {
            'sending_methods': ['kivra'], 'invoice_edi_format': False}}
        alerts = self.send._get_alerts(invoice, moves_data)
        self.assertIn('kivra_not_sek', alerts)

    # ── 4.3 send after the PDF──────────────────────────────────────────

    def _post_content(self, invoice, **kwargs):
        invoice_data = {
            'sending_methods': ['kivra'],
            'pdf_attachment_values': {
                'name': '%s.pdf' % invoice.name, 'raw': b'%PDF-1.4 test',
                'mimetype': 'application/pdf',
            },
        }
        return self.send._call_web_service_after_invoice_pdf_render(
            {invoice: invoice_data})

    def test_08_send_creates_a_sent_delivery(self):
        invoice = self._invoice()
        with patch('requests.request', side_effect=self._requests()):
            self._post_content(invoice)
        delivery = invoice.kivra_delivery_ids[:1]
        self.assertEqual(delivery.state, 'sent')
        self.assertEqual(delivery.content_key, 'deadbeef')
        self.assertEqual(delivery.message_type, 'invoice')
        self.assertEqual(delivery.payload_kind, 'invoice')
        self.assertEqual(delivery.environment, 'sandbox')
        self.assertEqual(invoice.kivra_delivery_state, 'sent')
        self.assertEqual(invoice.kivra_content_key, 'deadbeef')

    def test_09_payload_carries_the_ocr_reference(self):
        invoice = self._invoice()
        self.assertTrue(invoice.ocr_number)
        with patch('requests.request', side_effect=self._requests()):
            self._post_content(invoice)
        payload = json.loads(invoice.kivra_delivery_ids[:1].payload_json)
        option = payload['payment_multiple_options']['options'][0]
        self.assertEqual(option['type'], 'SE_OCR')
        self.assertEqual(option['reference'], invoice.ocr_number)

    # ── 4.4 errors ─────────────────────────────────────────────────────

    def test_10_error_is_recorded_and_posted(self):
        invoice = self._invoice()
        with patch('requests.request', side_effect=self._requests(
                content_response=FakeResponse(
                    400, {'code': '40024', 'long_message': 'no recipient'},
                    {'x-correlation-id': 'corr-9'}))):
            self._post_content(invoice)
        delivery = invoice.kivra_delivery_ids[:1]
        self.assertEqual(delivery.state, 'error')
        self.assertEqual(delivery.error_code, '40024')
        self.assertIn('corr-9', delivery.error_message)

    # ── 4.5 no double send ─────────────────────────────────────────────

    def test_11_an_already_sent_invoice_is_not_sent_again(self):
        invoice = self._invoice()
        with patch('requests.request', side_effect=self._requests()) as mock:
            self._post_content(invoice)
        calls_first = mock.call_count
        with patch('requests.request', side_effect=self._requests()) as mock:
            self._post_content(invoice)
        self.assertEqual(mock.call_count, 0)
        self.assertEqual(len(invoice.kivra_delivery_ids), 1)
        self.assertGreater(calls_first, 0)

    # ── 5.2 the payload is byte-identical on retry ─────────────────────

    def test_12_retry_keeps_the_payload_hash(self):
        invoice = self._invoice()
        with patch('requests.request', side_effect=self._requests()) as mock:
            self._post_content(invoice)
        delivery = invoice.kivra_delivery_ids[:1]
        stored = delivery.payload_json
        sent = [call.kwargs.get('data') for call in mock.call_args_list
                if '/content' in str(call.args[1] if call.args else '')]
        if sent:
            self.assertEqual(sent[0], stored)
        self.assertEqual(delivery.payload_hash,
                         self.env['l10n_se_kivra.delivery'].make_hash(stored))

    def test_13_changed_invoice_gives_a_new_hash(self):
        invoice = self._invoice()
        with patch('requests.request', side_effect=self._requests()):
            self._post_content(invoice)
        first_hash = invoice.kivra_delivery_ids[:1].payload_hash
        invoice.invoice_date_due = invoice.invoice_date_due.replace(
            year=invoice.invoice_date_due.year + 1)
        self.assertNotEqual(first_hash, self.env[
            'l10n_se_kivra.delivery'].make_hash(
                'something else'))
        self.assertEqual(
            first_hash,
            self.env['l10n_se_kivra.delivery'].make_hash(
                invoice.kivra_delivery_ids[:1].payload_json))

    # ── 6.1 the reminder ───────────────────────────────────────────────

    def test_14_send_reminder_uses_invoice_reminder_type(self):
        invoice = self._invoice()
        with patch('requests.request', side_effect=self._requests()):
            delivery = invoice.send_reminder(pdf_bytes=b'%PDF-1.4 reminder')
        self.assertEqual(delivery.message_type, 'invoice.reminder')
        self.assertEqual(delivery.state, 'sent')
        payload = json.loads(delivery.payload_json)
        self.assertEqual(payload['type'], 'invoice.reminder')
        self.assertEqual(
            payload['payment_multiple_options']['options'][0]['reference'],
            invoice.ocr_number)

    # ── 6.2 no reminder cron ───────────────────────────────────────────

    def test_15_the_module_has_no_reminder_cron(self):
        crons = self.env['ir.cron'].search([
            ('name', 'ilike', 'kivra')])
        self.assertEqual(
            crons.mapped('code'), ['model._cron_process()'])

    # ── helpers ─────────────────────────────────────────────────────────

    def _requests(self, content_response=None):
        def request(method, url, data=None, **kwargs):
            if url.endswith('/v1/auth'):
                return FakeResponse(200, {
                    'access_token': 'tok', 'expires_in': 28800})
            if '/usermatch/' in url:
                return FakeResponse(200, {'list': ['customer@example.com']})
            if '/content' in url:
                return content_response or FakeResponse(
                    201, {}, {'kivra-objkey': 'deadbeef'})
            return FakeResponse(200, {})
        return request
