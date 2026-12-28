# -*- coding: utf-8 -*-
# Copyright 2026 Vertel Sverige AB (https://vertel.se)
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl.html).
from unittest.mock import patch

from odoo.exceptions import UserError, ValidationError
from odoo.tests.common import TransactionCase


def http_requests():
    import odoo.addons.l10n_se_mynt_api.models.l10n_se_mynt_api_client as mod
    return mod.requests


class FakeResponse:
    def __init__(self, status=200, data=None):
        self.status_code = status
        self._data = data if data is not None else {}
        self.content = b'x'

    def json(self):
        return self._data


class TestMyntApiOnboarding(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        cls.connection = cls.env['l10n_se_mynt_api.connection'].create({
            'company_id': cls.company.id, 'environment': 'development',
            'partner_api_token': 'secret', 'webhook_token': 'hook',
        })

    def _person(self, name, role, **vals):
        return self.env['res.partner'].create(dict(
            {'name': name, 'mynt_role': role}, **vals))

    # ── Company ──────────────────────────────────────────────────────

    def test_company_is_registered_once_and_the_id_reused(self):
        with patch.object(
                http_requests(), 'request',
                return_value=FakeResponse(201, {'companyId': 'cmp_1'})) as mocked:
            self.connection.action_mynt_register_company()
            self.assertEqual(self.company.mynt_company_id, 'cmp_1')
            self.connection.action_mynt_register_company()
        self.assertEqual(mocked.call_count, 1)
        self.assertEqual(self.company.mynt_company_id, 'cmp_1')

    def test_the_company_external_id_is_stored_before_the_call(self):
        with patch.object(http_requests(), 'request',
                          return_value=FakeResponse(201, {'companyId': 'cmp_2'})):
            self.connection.action_mynt_register_company()
        self.assertTrue(self.company.mynt_external_id)

    # ── Persons and the ADMIN gate ────────────────────────────────────

    def test_no_admin_is_refused_before_the_call(self):
        self._person('Anna', 'CARD_HOLDER')
        with patch.object(http_requests(), 'request') as mocked:
            with self.assertRaises(ValidationError):
                self.connection.action_mynt_register_persons()
        mocked.assert_not_called()

    def test_one_admin_is_enough_to_send(self):
        self._person('Boss', 'ADMIN')
        self._person('Anna', 'CARD_HOLDER')
        with patch.object(
                http_requests(), 'request',
                return_value=FakeResponse(201, {'personId': 'per_1'})) as mocked:
            self.connection.action_mynt_register_persons()
        self.assertEqual(mocked.call_count, 2)

    def test_a_person_with_a_mynt_id_is_not_created_again(self):
        partner = self._person('Boss', 'ADMIN', mynt_person_id='per_1',
                               mynt_external_id='ext-boss')
        # A second person without an id needs registering; the one with an id
        # must never be created again.
        self._person('Anna', 'CARD_HOLDER', mynt_external_id='ext-anna')
        with patch.object(
                http_requests(), 'request',
                return_value=FakeResponse(201, {'personId': 'per_2'})) as mocked:
            self.connection.action_mynt_register_persons()
        self.assertEqual(mocked.call_count, 1)
        self.assertEqual(partner.mynt_person_id, 'per_1')

    def test_registration_writes_the_role_and_the_external_id(self):
        partner = self._person('Boss', 'ADMIN')
        with patch.object(http_requests(), 'request',
                          return_value=FakeResponse(201, {'personId': 'per_9'})):
            self.connection.action_mynt_register_persons()
        self.assertEqual(partner.mynt_person_id, 'per_9')
        self.assertEqual(partner.mynt_role, 'ADMIN')
        self.assertTrue(partner.mynt_external_id)

    # ── Onboarding ───────────────────────────────────────────────────

    def test_onboarding_url_is_stored_with_a_timestamp(self):
        with patch.object(http_requests(), 'request',
                          return_value=FakeResponse(200, {'url': 'https://onboarding.mynt.com/company/abc'})):
            self.connection.action_mynt_get_onboarding_url()
        self.assertEqual(self.connection.last_onboarding_url,
                         'https://onboarding.mynt.com/company/abc')
        self.assertTrue(self.connection.last_onboarding_at)

    def test_people_are_sent_to_the_onboarding_link(self):
        self._person('Boss', 'ADMIN', mynt_external_id='e1')
        self.connection.last_onboarding_url = 'https://onboarding.mynt.com/company/abc'
        with patch.object(http_requests(), 'post',
                          return_value=FakeResponse(204, {})) as mocked:
            self.connection.action_mynt_send_onboarding_people()
        args, kwargs = mocked.call_args
        import json
        body = json.loads(kwargs['data'])
        self.assertEqual(body['people'][0]['externalId'], 'e1')
        self.assertEqual(args[0], 'https://onboarding.mynt.com/company/abc')

    def test_sending_people_without_a_link_is_refused(self):
        with self.assertRaises(UserError):
            self.connection.action_mynt_send_onboarding_people()

    # ── KYC and deposit ─────────────────────────────────────────────

    def test_kyc_status_comes_from_mynt_only(self):
        with patch.object(http_requests(), 'request',
                          return_value=FakeResponse(200, {'kycStatus': 'PENDING',
                                                          'creditStatus': 'DISABLED'})):
            self.connection.action_mynt_check_kyc()
        self.assertEqual(self.connection.kyc_status, 'PENDING')
        self.assertEqual(self.connection.credit_status, 'DISABLED')

    def test_deposit_details_are_hidden_until_kyc_is_approved(self):
        with patch.object(http_requests(), 'request',
                          return_value=FakeResponse(200, {'kycStatus': 'PENDING'})):
            self.connection.action_mynt_check_kyc()
        self.assertFalse(self.connection.deposit_available)
        self.assertFalse(self.connection.deposit_info)

    def test_deposit_details_appear_when_kyc_is_approved(self):
        with patch.object(http_requests(), 'request',
                          side_effect=[
                              FakeResponse(200, {'kycStatus': 'APPROVED'}),
                              FakeResponse(200, {'bankgiro': '123-4567'})]):
            self.connection.action_mynt_check_kyc()
        self.assertTrue(self.connection.deposit_available)
        self.assertIn('123-4567', self.connection.deposit_info)

    def test_a_rejected_kyc_leaves_the_product_off(self):
        with patch.object(http_requests(), 'request',
                          return_value=FakeResponse(200, {'kycStatus': 'REJECTED'})):
            self.connection.action_mynt_check_kyc()
        self.assertEqual(self.connection.kyc_status, 'REJECTED')
        self.assertFalse(self.connection.deposit_available)
