# Copyright 2026 Vertel Sverige AB (https://vertel.se)
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl.html).

from unittest.mock import patch

from odoo.tests import tagged, TransactionCase

from ..models.l10n_se_kivra_client import KivraError, KivraSizeError


class FakeResponse:
    def __init__(self, status_code=200, json_data=None, headers=None,
                 content=b'{}'):
        self.status_code = status_code
        self._json = json_data or {}
        self.headers = headers or {}
        self.content = content
        self.text = str(json_data)

    def json(self):
        return self._json


@tagged('post_install', '-at_install')
class TestKivraClient(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env = cls.env(context=dict(cls.env.context, tracking_disable=True))
        cls.company = cls.env.ref('base.main_company')
        cls.connection = cls.env['l10n_se_kivra.connection'].create({
            'company_id': cls.company.id, 'environment': 'sandbox',
            'client_id': 'cid', 'client_secret': 'secret',
            'tenant_key': 'abcdef0123456789abcdef0123456789',
            'payment_method': 'bankgiro', 'account': '123-4567'})
        cls.client = cls.env['l10n_se_kivra.client']

    def _token_response(self, expires_in=28800):
        return FakeResponse(200, {
            'access_token': 'tok-1', 'token_type': 'Bearer',
            'expires_in': expires_in})

    # ── 2.1 token cache ────────────────────────────────────────────────

    def test_01_token_is_reused_until_it_expires(self):
        calls = []

        def request(method, url, **kwargs):
            calls.append(url)
            if url.endswith('/v1/auth'):
                return self._token_response()
            return FakeResponse(201, {}, {'kivra-objkey': 'deadbeef'})

        with patch('requests.request', side_effect=request):
            self.client.get_token(self.connection)
            self.client.get_token(self.connection)
            self.client.get_token(self.connection)
        self.assertEqual(calls.count(
            'https://sender.sandbox-api.kivra.com/v1/auth'), 1)

    def test_02_expired_token_is_renewed(self):
        calls = []

        def request(method, url, **kwargs):
            calls.append(url)
            return self._token_response()

        with patch('requests.request', side_effect=request):
            self.client.get_token(self.connection)
            self.connection.token_expires_at = '2020-01-01 00:00:00'
            self.client.get_token(self.connection)
        self.assertEqual(calls.count(
            'https://sender.sandbox-api.kivra.com/v1/auth'), 2)

    def test_03_content_is_posted_to_the_tenant_path(self):
        seen = {}

        def request(method, url, **kwargs):
            seen['url'] = url
            seen['headers'] = kwargs.get('headers', {})
            if url.endswith('/v1/auth'):
                return self._token_response()
            return FakeResponse(201, {}, {'kivra-objkey': 'abc123'})

        payload = {'email': 'a@b.se', 'subject': 'Test', 'type': 'invoice',
                   'parts': [], 'payment_multiple_options': {}}
        with patch('requests.request', side_effect=request):
            key, response = self.client.post_content(self.connection, payload)
        self.assertEqual(key, 'abc123')
        self.assertEqual(response.status_code, 201)
        self.assertTrue(seen['url'].endswith(
            '/v2/tenant/%s/content' % self.connection.tenant_key))
        self.assertTrue(seen['headers']['Authorization'].startswith('Bearer '))

    # ── 2.2 error parsing ──────────────────────────────────────────────

    def test_04_error_codes_are_translated(self):
        for code in ('40009', '40024', '40044'):
            response = FakeResponse(
                400, {'code': code, 'short_message': 'x',
                      'long_message': 'Kivra says'},
                {'x-correlation-id': 'corr-1', 'x-error-code': code})
            error = self.client.parse_error(response)
            self.assertIsInstance(error, KivraError)
            self.assertEqual(error.kivra_code, code)
            self.assertEqual(error.correlation_id, 'corr-1')
            self.assertIn(code, str(error))
            self.assertIn('corr-1', str(error))

    def test_05_server_error_is_retryable(self):
        error = self.client.parse_error(
            FakeResponse(503, {'code': '50000'}, {}))
        self.assertTrue(error.is_retryable())
        error4xx = self.client.parse_error(FakeResponse(400, {}, {}))
        self.assertFalse(error4xx.is_retryable())

    def test_06_details_are_kept(self):
        details = [{'field': 'subject', 'message': 'too long'}]
        error = self.client.parse_error(FakeResponse(
            400, {'code': '40001', 'details': details}, {}))
        self.assertEqual(error.details, details)
        self.assertIn('subject', str(error))

    # ── 2.3 the 1 MB limit ─────────────────────────────────────────────

    def test_07_too_large_payload_is_refused_before_the_call(self):
        payload = {'parts': [{'data': 'x' * 1_100_000}]}
        with self.assertRaises(KivraSizeError):
            self.client.check_content_size(payload)
        self.assertGreater(self.client.payload_size(payload), 1_000_000)

    def test_08_responsive_part_raises_the_limit(self):
        payload = {'parts': [{'data': 'x' * 1_100_000,
                              'responsive_part': {'data': 'y'}}]}
        self.assertGreaterEqual(self.client.check_content_size(payload),
                                1_100_000)

    # ── 3.1 usermatch ──────────────────────────────────────────────────

    def test_09_verified_email_match_filters_the_list(self):
        seen = {}

        def request(method, url, data=None, **kwargs):
            if url.endswith('/v1/auth'):
                return self._token_response()
            seen['url'] = url
            seen['data'] = data
            return FakeResponse(200, {'list': ['a@b.se']})

        with patch('requests.request', side_effect=request):
            found = self.client.match_verified_email(
                self.connection, ['a@b.se', 'nope@b.se'])
        self.assertEqual(found, ['a@b.se'])
        self.assertTrue(seen['url'].endswith('/usermatch/verified_email'))
        self.assertIn('"list"', seen['data'])

    def test_10_ssn_and_vatnr_match(self):
        urls = []

        def request(method, url, data=None, **kwargs):
            if url.endswith('/v1/auth'):
                return self._token_response()
            urls.append(url)
            return FakeResponse(200, {'list': []})

        with patch('requests.request', side_effect=request):
            self.client.match_ssn(self.connection, ['198001011234'])
            self.client.match_vatnr(self.connection, ['SE556840226601'])
        self.assertTrue(urls[0].endswith('/usermatch/ssn'))
        self.assertTrue(urls[1].endswith('/companymatch/vatnr'))
