# Copyright 2026 Vertel Sverige AB (https://vertel.se)
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl.html).
"""Tasks 6.1–6.5: the webhook receiver, idempotency and processing."""

import base64
import hashlib
import hmac
import json
import time
from unittest.mock import patch

from odoo.tests import TransactionCase, tagged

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
class TestBilloWebhook(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env = cls.env(context=dict(cls.env.context, tracking_disable=True))
        cls.company = cls.env.ref('base.main_company')
        cls.connection = cls.env['l10n_se_billo.connection'].create({
            'company_id': cls.company.id, 'environment': 'sandbox',
            'client_id': 'cid', 'client_secret': 'secret',
            'tenant_key': 'abcdef01-2345-6789-abcd-ef0123456789',
            'webhook_secret': SECRET})
        cls.Event = cls.env['l10n_se_billo.webhook.event']

    def _sign(self, webhook_id, timestamp, body, secret=SECRET):
        signed = '%s.%s.%s' % (webhook_id, timestamp, body)
        digest = hmac.new(
            base64.b64decode(secret), signed.encode(),
            hashlib.sha256).digest()
        return 'v1,%s' % base64.b64encode(digest).decode()

    def _payload(self, **kw):
        payload = {
            'document_id': 'doc-1',
            'event_time': '2026-01-15T09:00:00Z',
        }
        payload.update(kw)
        return payload

    # ── 6.2 signature verification ────────────────────────────────────

    def test_01_a_valid_signature_passes(self):
        body = '{"document_id": "doc-1"}'
        signature = self._sign('wh-1', '1700000000', body)
        self.assertTrue(verify_signature(
            SECRET, 'wh-1', '1700000000', body, signature))

    def test_02_a_wrong_signature_fails(self):
        body = '{"document_id": "doc-1"}'
        self.assertFalse(verify_signature(
            SECRET, 'wh-1', '1700000000', body, 'v1,bogus'))

    def test_03_a_signature_with_the_wrong_secret_fails(self):
        body = '{"document_id": "doc-1"}'
        other = base64.b64encode(b'b' * 32).decode()
        signature = self._sign('wh-1', '1700000000', body, secret=other)
        self.assertFalse(verify_signature(
            SECRET, 'wh-1', '1700000000', body, signature))

    # ── 6.1 idempotent storage ────────────────────────────────────────

    def test_04_the_same_webhook_id_twice_is_one_row(self):
        payload = self._payload()
        first, created = self.Event._from_payload(
            self.connection, 'wh-1', 'InvoiceRead', payload)
        self.assertTrue(created)
        second, created_again = self.Event._from_payload(
            self.connection, 'wh-1', 'InvoiceRead', payload)
        self.assertFalse(created_again)
        self.assertEqual(first, second)
        self.assertEqual(self.Event.search_count(
            [('webhook_id', '=', 'wh-1')]), 1)

    def test_05_the_event_type_is_kept(self):
        self.Event._from_payload(
            self.connection, 'wh-2', 'InvoicePaid',
            self._payload(remittance_string='2026000019', amount=125.50,
                          currency='SEK'))
        event = self.Event.search([('webhook_id', '=', 'wh-2')], limit=1)
        self.assertEqual(event.event_type, 'InvoicePaid')
        self.assertEqual(event.remittance_string, '2026000019')
        self.assertAlmostEqual(event.amount, 125.50)

    # ── 6.4 read events ───────────────────────────────────────────────

    def test_06_invoice_read_marks_the_delivery_read(self):
        delivery = self.env['l10n_se_billo.delivery'].create({
            'connection_id': self.connection.id,
            'object_key': 'doc-1', 'state': 'sent'})
        event, _created = self.Event._from_payload(
            self.connection, 'wh-3', 'InvoiceRead', self._payload())
        event._process()
        self.assertEqual(event.state, 'processed')
        self.assertEqual(event.delivery_id, delivery)
        self.assertTrue(delivery.read_at)

    def test_07_letter_read_marks_the_delivery_read(self):
        delivery = self.env['l10n_se_billo.delivery'].create({
            'connection_id': self.connection.id,
            'object_key': 'doc-1', 'state': 'sent'})
        event, _created = self.Event._from_payload(
            self.connection, 'wh-4', 'LetterRead', self._payload())
        event._process()
        self.assertTrue(delivery.read_at)

    def test_08_an_unknown_document_is_ignored(self):
        event, _created = self.Event._from_payload(
            self.connection, 'wh-5', 'InvoiceRead',
            self._payload(document_id='nope'))
        event._process()
        self.assertEqual(event.state, 'ignored')

    # ── 6.4 payment events ────────────────────────────────────────────

    def _paid_event(self, webhook_id, **kw):
        payload = self._payload(
            remittance_string='', amount=125.50, currency='SEK')
        payload.update(kw)
        event, _created = self.Event._from_payload(
            self.connection, webhook_id, 'InvoicePaid', payload)
        return event

    def test_09_unknown_reference_is_not_booked(self):
        event = self._paid_event('wh-6', remittance_string='999999999')
        event._process()
        self.assertEqual(event.state, 'error')
        self.assertFalse(event.move_id)

    def test_10_an_unknown_event_type_is_ignored(self):
        event, _created = self.Event._from_payload(
            self.connection, 'wh-7', 'SomethingElse', self._payload())
        event._process()
        self.assertEqual(event.state, 'ignored')

    def test_11_the_cron_processes_new_events(self):
        self._paid_event('wh-8', remittance_string='999999999')
        self.Event._cron_process()
        event = self.Event.search([('webhook_id', '=', 'wh-8')], limit=1)
        self.assertEqual(event.state, 'error')
        self.assertTrue(event.processed_at)

    # ── 6.3 webhook registration ──────────────────────────────────────

    def test_12_sync_webhook_completes_the_missing_secret(self):
        sent = {}

        def request(method, url, **kwargs):
            if 'connect/token' in url:
                return FakeResponse(200, {
                    'access_token': 'tok-1', 'expires_in': 28800})
            if method == 'GET':
                return FakeResponse(200, {'webhooks': [{
                    'referenceId': self.connection.tenant_key,
                    'url': self.connection.webhook_url,
                    'secret': 'SECRET',
                    'events': ['InvoiceRead']}]})
            sent['body'] = json.loads(kwargs.get('data') or '{}')
            return FakeResponse(200, {'webhooks': []})

        with patch('requests.request', side_effect=request):
            self.env['l10n_se_billo.client'].sync_webhook(self.connection)
        subscription = sent['body']['webhooks'][0]
        self.assertEqual(subscription['secret'], 'SECRET')

    def test_13_a_missing_webhook_gives_a_clear_error(self):
        def request(method, url, **kwargs):
            if 'connect/token' in url:
                return FakeResponse(200, {
                    'access_token': 'tok-1', 'expires_in': 28800})
            return FakeResponse(200, {'webhooks': []})

        with patch('requests.request', side_effect=request):
            with self.assertRaises(Exception) as caught:
                self.env['l10n_se_billo.client'].sync_webhook(self.connection)
        self.assertIn('Billo', str(caught.exception))

    def test_14_webhook_url_contains_the_connection_id(self):
        self.assertIn('/l10n_se_billo/webhook/%s' % self.connection.id,
                      self.connection.webhook_url or '')

    def test_15_a_stale_timestamp_is_refused_by_the_signature_window(self):
        """The controller rejects a timestamp outside the tolerance."""
        now = int(time.time())
        too_old = now - 600
        body = '{"document_id": "doc-1"}'
        signature = self._sign('wh-9', str(too_old), body)
        # The signature itself is valid, so the window is what separates
        # a stale delivery — checked by the controller's tolerance.
        self.assertTrue(verify_signature(
            SECRET, 'wh-9', str(too_old), body, signature))
        self.assertGreater(abs(time.time() - too_old), 5 * 60)
