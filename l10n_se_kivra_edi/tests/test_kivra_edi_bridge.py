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
class TestKivraEdiBridge(TransactionCase):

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
            'name': 'Kivra EDI Customer', 'email': 'edi@example.com',
            'is_company': False, 'company_id': cls.company.id})
        cls.channel = cls.env['edi.channel'].search(
            [('code', '=', 'kivra')], limit=1)
        cls.transport = cls.env['edi.transport'].search(
            [('channel_id', '=', cls.channel.id),
             ('transport_type', '=', 'kivra')], limit=1)
        cls.send = cls.env['account.move.send']

    def _invoice(self):
        journal = self.env['account.journal'].search([
            ('type', '=', 'sale'), ('company_id', '=', self.company.id)],
            limit=1)
        sek = self.env.ref('base.SEK')
        sek.active = True
        account = self.env['account.account'].search([
            ('account_type', '=', 'income'),
            ('company_ids', 'in', [self.company.id])], limit=1)
        invoice = self.env['account.move'].create({
            'move_type': 'out_invoice', 'partner_id': self.partner.id,
            'journal_id': journal.id,
            'currency_id': sek.id,
            'invoice_line_ids': [(0, 0, {
                'name': 'Test', 'quantity': 1, 'price_unit': 100.0,
                'account_id': account.id})],
        })
        invoice.action_post()
        return invoice

    def _requests(self):
        def request(method, url, data=None, **kwargs):
            if url.endswith('/v1/auth'):
                return FakeResponse(200, {
                    'access_token': 'tok', 'expires_in': 28800})
            if '/usermatch/' in url:
                return FakeResponse(200, {'list': ['edi@example.com']})
            if '/content' in url:
                return FakeResponse(201, {}, {'kivra-objkey': 'kivrakey01'})
            return FakeResponse(200, {})
        return request

    # ── the module is a real bridge ────────────────────────────────────

    def test_01_auto_install_bridge_exists(self):
        module = self.env['ir.module.module'].search(
            [('name', '=', 'l10n_se_kivra_edi')])
        self.assertTrue(module)
        self.assertEqual(module.state, 'installed')
        self.assertTrue(module.auto_install)

    def test_02_kivra_transport_exists_with_format(self):
        self.assertTrue(self.transport)
        self.assertEqual(self.transport.transport_type, 'kivra')
        self.assertTrue(self.transport._get_format_for('invoice'))
        self.assertTrue(self.transport._get_format_for('invoice.reminder'))

    # ── 7.1 with both installed the envelope is used ──────────────────

    def test_03_queue_creates_an_envelope_instead_of_posting(self):
        invoice = self._invoice()
        with patch('requests.request', side_effect=self._requests()) as mock:
            self.send._kivra_send_invoice(
                invoice, {'pdf_attachment_values': {
                    'name': '%s.pdf' % invoice.name,
                    'raw': b'%PDF-1.4'}})
        envelope = self.env['edi.envelope'].search([
            ('res_model', '=', 'account.move'), ('res_id', '=', invoice.id)])
        self.assertTrue(envelope)
        self.assertEqual(envelope.queue_state, 'queued')
        self.assertEqual(envelope.channel_id, self.channel)
        self.assertEqual(envelope.transport_id, self.transport)
        # nothing posted yet: the queue has not run
        self.assertEqual(mock.call_count, 2)  # auth + usermatch, no content

    def test_04_the_envelope_payload_is_the_stored_payload(self):
        invoice = self._invoice()
        with patch('requests.request', side_effect=self._requests()):
            self.send._kivra_send_invoice(
                invoice, {'pdf_attachment_values': {
                    'name': '%s.pdf' % invoice.name, 'raw': b'%PDF-1.4'}})
        envelope = self.env['edi.envelope'].search([
            ('res_model', '=', 'account.move'), ('res_id', '=', invoice.id)])
        delivery = invoice.kivra_delivery_ids[:1]
        self.assertEqual(envelope.payload_hash, delivery.payload_hash)

    def test_05_the_queue_sends_the_envelope(self):
        invoice = self._invoice()
        with patch('requests.request', side_effect=self._requests()):
            self.send._kivra_send_invoice(
                invoice, {'pdf_attachment_values': {
                    'name': '%s.pdf' % invoice.name, 'raw': b'%PDF-1.4'}})
        envelope = self.env['edi.envelope'].search([
            ('res_model', '=', 'account.move'), ('res_id', '=', invoice.id)])
        with patch('requests.request', side_effect=self._requests()):
            self.env['edi.envelope']._cron_process_queue()
        envelope.invalidate_recordset()
        self.assertEqual(envelope.queue_state, 'accepted')
        self.assertEqual(envelope.state, 'sent')

    def test_06_without_the_transport_it_posts_directly(self):
        invoice = self._invoice()
        self.transport.unlink()
        with patch('requests.request', side_effect=self._requests()) as mock:
            self.send._kivra_send_invoice(
                invoice, {'pdf_attachment_values': {
                    'name': '%s.pdf' % invoice.name, 'raw': b'%PDF-1.4'}})
        self.assertFalse(self.env['edi.envelope'].search([
            ('res_model', '=', 'account.move'), ('res_id', '=', invoice.id)]))
        self.assertEqual(invoice.kivra_delivery_ids[:1].state, 'sent')
        # the content was posted directly (the queue never ran)
        self.assertTrue(any('/content' in str(call.args[1] if call.args else '')
                            for call in mock.call_args_list))

    # ── the transport contract ────────────────────────────────────────

    def test_07_transport_resolve(self):
        result = self.transport.resolve(self.partner, ['invoice'])
        self.assertEqual(result.get('channel'), 'kivra')
        self.assertTrue(result.get('reachable'))

    def test_08_transport_pack_uses_the_stored_payload(self):
        invoice = self._invoice()
        with patch('requests.request', side_effect=self._requests()):
            self.send._kivra_send_invoice(
                invoice, {'pdf_attachment_values': {
                    'name': '%s.pdf' % invoice.name, 'raw': b'%PDF-1.4'}})
        envelope = self.env['edi.envelope'].search([
            ('res_model', '=', 'account.move'), ('res_id', '=', invoice.id)])
        packed = self.transport._get_transport_type().pack(
            self.transport, envelope.message_ids)
        self.assertEqual(json.loads(packed['payload'].decode('utf-8'))
                         ['type'], 'invoice')

    def test_09_transport_send_records_the_key(self):
        invoice = self._invoice()
        with patch('requests.request', side_effect=self._requests()):
            self.send._kivra_send_invoice(
                invoice, {'pdf_attachment_values': {
                    'name': '%s.pdf' % invoice.name, 'raw': b'%PDF-1.4'}})
        envelope = self.env['edi.envelope'].search([
            ('res_model', '=', 'account.move'), ('res_id', '=', invoice.id)])
        envelope.write({'payload': envelope.payload.decode('utf-8').encode('utf-8')})
        with patch('requests.request', side_effect=self._requests()):
            result = self.transport.send_envelope(envelope)
        self.assertEqual(result.get('provider_ref'), 'kivrakey01')
        self.assertEqual(invoice.kivra_delivery_ids[:1].content_key,
                         'kivrakey01')

    def test_10_parse_receipt_maps_settled(self):
        receipt = self.transport.parse_receipt({
            'payment_event': 'settled', 'content_key': 'ck-1',
            'remittance_string': '426523791'})
        self.assertEqual(receipt['kind'], 'recipient_acknowledged')
        self.assertEqual(receipt['external_ref'], 'ck-1')
        self.assertEqual(receipt['correlation_key'], '426523791')
