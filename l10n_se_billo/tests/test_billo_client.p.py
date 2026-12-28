# Copyright 2026 Vertel Sverige AB (https://vertel.se)
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl.html).

from unittest.mock import patch

from odoo.tests import TransactionCase, tagged

from ..models.l10n_se_billo_client import BilloError, BilloSizeError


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
class TestBilloClient(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env = cls.env(context=dict(cls.env.context, tracking_disable=True))
        cls.company = cls.env.ref('base.main_company')
        cls.connection = cls.env['l10n_se_billo.connection'].create({
            'company_id': cls.company.id, 'environment': 'sandbox',
            'client_id': 'cid', 'client_secret': 'secret',
            'tenant_key': 'abcdef01-2345-6789-abcd-ef0123456789',
            'payment_method': '1', 'account': '123-4567'})
        cls.client = cls.env['l10n_se_billo.client']

    def _token_response(self, expires_in=28800):
        return FakeResponse(200, {
            'access_token': 'tok-1', 'token_type': 'bearer',
            'expires_in': expires_in})

    # ── 2.1 token cache ────────────────────────────────────────────────

    def test_01_token_is_reused_until_it_expires(self):
        calls = []

        def request(method, url, **kwargs):
            calls.append(url)
            if 'connect/token' in url:
                return self._token_response()
            return FakeResponse(201, {}, {'billo-objkey': 'deadbeef'})

        with patch('requests.request', side_effect=request):
            self.client.get_token(self.connection)
            self.client.get_token(self.connection)
            self.client.get_token(self.connection)
        self.assertEqual(calls.count(
            'https://sandbox-identity.billo.life/connect/token'), 1)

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
            'https://sandbox-identity.billo.life/connect/token'), 2)

    def test_03_token_request_is_form_data(self):
        seen = {}

        def request(method, url, **kwargs):
            seen['data'] = kwargs.get('data')
            seen['url'] = url
            return self._token_response()

        with patch('requests.request', side_effect=request):
            self.client.get_token(self.connection)
        self.assertEqual(seen['data']['grant_type'], 'client_credentials')
        self.assertEqual(seen['data']['client_id'], 'cid')
        self.assertEqual(seen['data']['client_secret'], 'secret')

    def test_04_content_is_posted_to_the_tenant_path(self):
        seen = {}

        def request(method, url, **kwargs):
            seen['url'] = url
            if 'connect/token' in url:
                return self._token_response()
            return FakeResponse(201, {}, {'billo-objkey': 'abc123'})

        with patch('requests.request', side_effect=request):
            key, response = self.client.post_content(
                self.connection, {'subject': 'x'})
        self.assertEqual(seen['url'],
                         'https://sandbox-sender-api.billo.life/v1/tenant/'
                         'abcdef01-2345-6789-abcd-ef0123456789/content')
        self.assertEqual(key, 'abc123')
        self.assertEqual(response.status_code, 201)

    # ── 2.2 401 retry ─────────────────────────────────────────────────

    def test_05_401_renews_the_token_once_and_retries(self):
        posted = []

        def request(method, url, **kwargs):
            if 'connect/token' in url:
                posted.append('token')
                return self._token_response()
            posted.append('content')
            if posted.count('content') == 1:
                return FakeResponse(401, {
                    'code': 401, 'short_message': 'Unauthorized'})
            return FakeResponse(201, {}, {'billo-objkey': 'k2'})

        with patch('requests.request', side_effect=request):
            key, _response = self.client.post_content(
                self.connection, {'subject': 'x'})
        self.assertEqual(key, 'k2')
        self.assertEqual(posted.count('token'), 2)

    # ── 2.3 error model ───────────────────────────────────────────────

    def test_06_4xx_is_not_retryable(self):
        error = BilloError('bad', http_status=400)
        self.assertFalse(error.is_retryable())

    def test_07_5xx_is_retryable(self):
        error = BilloError('boom', http_status=500)
        self.assertTrue(error.is_retryable())

    def test_08_error_body_is_parsed(self):
        response = FakeResponse(400, {
            'code': 400, 'short_message': 'Bad request',
            'long_message': 'The ssn field has the wrong format'})
        error = self.client.parse_error(response)
        self.assertEqual(error.billo_code, '400')
        self.assertEqual(error.short_message, 'Bad request')
        self.assertEqual(error.long_message,
                         'The ssn field has the wrong format')

    def test_09_40105_is_explained(self):
        response = FakeResponse(400, {'code': 40105})
        error = self.client.parse_error(response)
        self.assertIn('cannot receive content', str(error))

    # ── size ──────────────────────────────────────────────────────────

    def test_10_a_too_large_payload_is_refused_before_the_call(self):
        payload = {'data': 'x' * 10_000_001}
        with self.assertRaises(BilloSizeError):
            self.client.post_content(self.connection, payload)

    # ── 3.1 recipient matching ────────────────────────────────────────

    def test_11_usermatch_sends_a_list_and_returns_the_filtered_one(self):
        seen = {}

        def request(method, url, **kwargs):
            if 'connect/token' in url:
                return self._token_response()
            seen['url'] = url
            seen['data'] = kwargs.get('data')
            return FakeResponse(200, {'ssns': ['191212121212']})

        with patch('requests.request', side_effect=request):
            found = self.client.match_ssn(
                self.connection, ['191212121212', '200001011234'])
        self.assertEqual(found, ['191212121212'])
        self.assertIn('/usermatch', seen['url'])
        self.assertIn('ssns', seen['data'])

    def test_12_upi_passport_and_vatnr_endpoints(self):
        urls = []

        def request(method, url, **kwargs):
            if 'connect/token' in url:
                return self._token_response()
            urls.append(url)
            return FakeResponse(200, {'upis': [], 'passports': [],
                                      'vatns': []})

        with patch('requests.request', side_effect=request):
            self.client.match_upi(self.connection, ['u1'])
            self.client.match_passport(self.connection, ['p1'])
            self.client.match_vatnr(self.connection, ['SE559138671801'])
        self.assertTrue(any('/usermatch/upi' in url for url in urls))
        self.assertTrue(any('/usermatch/passport' in url for url in urls))
        self.assertTrue(any('/companymatch/vatnr' in url for url in urls))
