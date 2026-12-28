# -*- coding: utf-8 -*-
# Copyright 2026 Vertel Sverige AB (https://vertel.se)
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl.html).
import json
from unittest.mock import patch

from odoo.exceptions import UserError, ValidationError
from odoo.tests.common import TransactionCase

def http_requests():
    """The requests library the client imported.

    The client is an AbstractModel, not an object to monkeypatch; the
    outbound HTTP call itself is what gets replaced.
    """
    import odoo.addons.l10n_se_mynt_api.models.l10n_se_mynt_api_client as mod
    return mod.requests


class FakeResponse:
    def __init__(self, status=200, data=None, content=True):
        self.status_code = status
        self._data = data if data is not None else {}
        self.content = b'x' if content else b''

    def json(self):
        return self._data


class TestMyntApiClient(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        cls.connection = cls.env['l10n_se_mynt_api.connection'].create({
            'company_id': cls.company.id, 'environment': 'development',
            'partner_api_token': 'secret',
        })
        cls.Client = cls.env['l10n_se_mynt_api.client']

    def test_headers_carry_the_partner_api_token(self):
        headers = self.Client.headers(self.connection)
        self.assertEqual(headers['partner-api-token'], 'secret')
        self.assertEqual(headers['Content-Type'], 'application/json')

    def test_status_mapping_follows_the_contract(self):
        m = self.Client.map_response
        self.assertEqual(m('POST', '/x', 201, {}, 'e')['outcome'], 'created')
        self.assertEqual(m('POST', '/x', 200, {}, 'e')['outcome'], 'exists')
        self.assertEqual(m('POST', '/x', 409, {}, 'e')['outcome'], 'conflict')
        self.assertEqual(m('POST', '/x', 400, {}, 'e')['outcome'], 'request_error')
        self.assertEqual(m('POST', '/x', 500, {}, 'e')['outcome'], 'server_error')

    def test_only_5xx_and_network_errors_are_retryable(self):
        self.assertTrue(self.Client.retryable({'outcome': 'server_error'}))
        self.assertTrue(self.Client.retryable({'outcome': 'network_error'}))
        self.assertFalse(self.Client.retryable({'outcome': 'request_error'}))
        self.assertFalse(self.Client.retryable({'outcome': 'conflict'}))

    def test_unknown_fields_are_ignored_and_order_does_not_matter(self):
        payload = {'id': 'c1', 'brandNewField': 1, 'name': 'X'}
        result = self.Client.map_response('POST', '/x', 201, payload)
        self.assertEqual(self.Client.resource_id(result['data']), 'c1')

    def test_create_company_sends_the_external_id(self):
        response = FakeResponse(201, {'companyId': 'cmp_1'})
        with patch.object(http_requests(), 'request',
                          return_value=response) as mocked:
            company_id, _result = self.Client.create_company(
                self.connection, 'ext-1', {'name': 'Bad'})
        self.assertEqual(company_id, 'cmp_1')
        args, kwargs = mocked.call_args
        self.assertEqual(args[1], 'https://partner-api.dev.mynt.se/v1/companies')
        body = json.loads(kwargs['data'])
        self.assertEqual(body['externalId'], 'ext-1')

    def test_conflict_raises_and_does_not_retry(self):
        with patch.object(http_requests(), 'request',
                          return_value=FakeResponse(409, {})) as mocked:
            with self.assertRaises(UserError):
                self.Client.create_person(self.connection, 'ext-2', {'name': 'A'})
        self.assertEqual(mocked.call_count, 1)

    def test_server_error_is_a_retryable_error(self):
        with patch.object(http_requests(), 'request',
                          return_value=FakeResponse(500, {})):
            with self.assertRaises(UserError):
                self.Client.create_person(self.connection, 'ext-3', {'name': 'A'})

    def test_get_deposit_info_null_is_no_topup_yet(self):
        with patch.object(
                http_requests(), 'request',
                return_value=FakeResponse(200, {}, content=False)):
            info, _result = self.Client.get_deposit_info(self.connection)
        self.assertIsNone(info)

    def test_p2p_refuses_an_unknown_unit_before_the_call(self):
        with patch.object(http_requests(), 'request') as mocked:
            with self.assertRaises(ValidationError):
                self.Client.create_p2p(self.connection, 'p1', -10.0, 'PARSNIP')
        mocked.assert_not_called()

    def test_p2p_sends_a_signed_amount_and_a_valid_unit(self):
        with patch.object(http_requests(), 'request',
                          return_value=FakeResponse(201, {})) as mocked:
            self.Client.create_p2p(self.connection, 'p1', -10.0, 'PIEC', 'x')
        _args, kwargs = mocked.call_args
        body = json.loads(kwargs['data'])
        self.assertEqual(body['amount'], -10.0)
        self.assertEqual(body['unit'], 'PIEC')
        self.assertEqual(body['personId'], 'p1')
