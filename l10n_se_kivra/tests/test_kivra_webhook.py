# Copyright 2026 Vertel Sverige AB (https://vertel.se)
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl.html).

import base64
import hashlib
import hmac
import json
import time
from unittest.mock import patch

from odoo.tests import tagged, TransactionCase

from ..controllers.main import verify_signature

SECRET = base64.b64encode(b'a' * 32).decode()


class FakeResponse:
    def __init__(self, status_code=200, json_data=None, headers=None):
        self.status_code = status_code
        self._json = json_data or {}
        self.headers = headers or {}
        self.content = b'{}'
        self.text = str(json_data)

    def json(self):
        return self._json


@tagged('post_install', '-at_install')
class TestKivraWebhook(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env = cls.env(context=dict(cls.env.context, tracking_disable=True))
        cls.company = cls.env.ref('base.main_company')
        cls.connection = cls.env['l10n_se_kivra.connection'].create({
            'company_id': cls.company.id, 'environment': 'sandbox',
            'client_id': 'cid', 'client_secret': 'secret',
            'tenant_key': 'abcdef0123456789abcdef0123456789',
            'webhook_secret': SECRET})
        cls.Event = cls.env['l10n_se_kivra.webhook.event']

    def _sign(self, webhook_id, timestamp, body, secret=SECRET):
        signed = '%s.%s.%s' % (webhook_id, timestamp, body)
        digest = hmac.new(
            base64.b64decode(secret), signed.encode(), hashlib.sha256).digest()
        return 'v1,%s' % base64.b64encode(digest).decode()

    def _payload(self, event='settled', amount='123.50',
                 reference='426523791', event_id='evt-1'):
        return {
            'id': event_id, 'timestamp': '2025-04-24T13:45:10Z',
            'type': 'payment_callback',
            'data': {
                'content_key': 'ck-1', 'payment_type': 'bank',
                'payment_event': event, 'event_time': '2025-04-24T13:44:58Z',
                'amount': amount, 'currency': 'SEK',
                'remittance_type': 'SE_OCR',
                'remittance_string': reference,
                'due_date': '2025-05-01', 'pay_date': '2025-04-24',
            }}

    # ── 7.1 idempotent storage ─────────────────────────────────────────

    def test_01_same_event_twice_is_one_row(self):
        payload = self._payload()
        first, created = self.Event._from_payload(
            self.connection, 'wh-1', payload)
        self.assertTrue(created)
        again, created_again = self.Event._from_payload(
            self.connection, 'wh-1', payload)
        self.assertFalse(created_again)
        self.assertEqual(first, again)
        self.assertEqual(len(self.Event.search([
            ('webhook_id', '=', 'wh-1')])), 1)

    # ── 7.2 signature verification ─────────────────────────────────────

    def test_02_correct_signature_verifies(self):
        body = json.dumps(self._payload())
        signature = self._sign('wh-2', '1700000000', body)
        self.assertTrue(verify_signature(
            SECRET, 'wh-2', '1700000000', body, signature))

    def test_03_bad_signature_is_refused(self):
        body = json.dumps(self._payload())
        signature = self._sign('wh-3', '1700000000', body, secret=base64.b64encode(b'b' * 32).decode())
        self.assertFalse(verify_signature(
            SECRET, 'wh-3', '1700000000', body, signature))

    def test_04_changed_body_breaks_the_signature(self):
        body = json.dumps(self._payload())
        signature = self._sign('wh-4', '1700000000', body)
        self.assertFalse(verify_signature(
            SECRET, 'wh-4', '1700000000', body + ' ', signature))

    def test_05_multiple_signatures_one_matches(self):
        body = json.dumps(self._payload())
        good = self._sign('wh-5', '1700000000', body)
        self.assertTrue(verify_signature(
            SECRET, 'wh-5', '1700000000', body, 'v1,bogus== ' + good))

    # ── 7.4 processing ─────────────────────────────────────────────────

    def _invoice(self, ocr='426523791', amount=123.5):
        partner = self.env['res.partner'].create({
            'name': 'Webhook Customer', 'email': 'wh@example.com',
            'is_company': False})
        journal = self.env['account.journal'].search([
            ('type', '=', 'sale'), ('company_id', '=', self.company.id)],
            limit=1)
        invoice = self.env['account.move'].create({
            'move_type': 'out_invoice', 'partner_id': partner.id,
            'journal_id': journal.id,
            'invoice_line_ids': [(0, 0, {
                'name': 'Test', 'quantity': 1, 'price_unit': amount})]})
        invoice.action_post()
        invoice.ocr_number = ocr
        return invoice

    def test_06_settled_registers_the_payment(self):
        invoice = self._invoice(ocr='426523791@x')
        invoice.write({'ocr_number': '426523791'})
        event, _created = self.Event._from_payload(
            self.connection, 'wh-6', self._payload())
        event._process()
        self.assertEqual(event.state, 'processed')
        self.assertEqual(event.move_id, invoice)
        invoice.invalidate_recordset()
        self.assertLess(invoice.amount_residual, 123.5)

    def test_07_unknown_reference_books_nothing(self):
        self._invoice(ocr='426523791')
        event, _created = self.Event._from_payload(
            self.connection, 'wh-7',
            self._payload(reference='999999999'))
        event._process()
        self.assertEqual(event.state, 'error')
        self.assertFalse(event.move_id)

    def test_08_scheduled_is_logged_not_booked(self):
        invoice = self._invoice(ocr='426523791')
        event, _created = self.Event._from_payload(
            self.connection, 'wh-8', self._payload(event='scheduled'))
        event._process()
        self.assertEqual(event.state, 'processed')
        invoice.invalidate_recordset()
        self.assertEqual(invoice.amount_residual, 123.5)
        self.assertTrue(invoice.message_ids)

    def test_09_declined_is_ignored(self):
        invoice = self._invoice(ocr='426523791')
        payload = self._payload()
        payload['type'] = 'invoice_declined'
        event, _created = self.Event._from_payload(
            self.connection, 'wh-9', payload)
        event._process()
        self.assertEqual(event.state, 'ignored')
        invoice.invalidate_recordset()
        self.assertEqual(invoice.amount_residual, 123.5)

    def test_10_cron_processes_the_queue(self):
        self._invoice(ocr='426523791')
        self.Event._from_payload(self.connection, 'wh-10', self._payload())
        self.Event._cron_process()
        self.assertFalse(self.Event.search([('state', '=', 'new')]))

    # ── 7.3 webhook definition ─────────────────────────────────────────

    def test_11_registering_the_webhook_saves_the_secret(self):
        def request(method, url, data=None, **kwargs):
            if url.endswith('/v1/auth'):
                return FakeResponse(200, {
                    'access_token': 'tok', 'expires_in': 28800})
            if url.endswith('/v2/webhooks/payments'):
                return FakeResponse(201, {'id': 'def-1', 'secret': 'NEWSEC'})
            return FakeResponse(200, {})

        with patch('requests.request', side_effect=request):
            self.connection.action_kivra_register_webhook()
        self.assertEqual(self.connection.webhook_definition_id, 'def-1')
        self.assertEqual(self.connection.webhook_secret, 'NEWSEC')

    def test_12_test_delivery_calls_the_test_endpoint(self):
        self.connection.webhook_definition_id = 'def-1'
        seen = []

        def request(method, url, data=None, **kwargs):
            seen.append(url)
            if url.endswith('/v1/auth'):
                return FakeResponse(200, {
                    'access_token': 'tok', 'expires_in': 28800})
            return FakeResponse(200, {})

        with patch('requests.request', side_effect=request):
            self.connection.action_kivra_test_webhook()
        self.assertTrue(any(u.endswith('/def-1/test') for u in seen))
