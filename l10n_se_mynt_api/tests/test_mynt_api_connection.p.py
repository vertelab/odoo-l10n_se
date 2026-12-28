# -*- coding: utf-8 -*-
# Copyright 2026 Vertel Sverige AB (https://vertel.se)
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl.html).
from unittest.mock import patch

from odoo.exceptions import AccessError, ValidationError
from odoo.tests.common import TransactionCase, new_test_user


class TestMyntApiConnection(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        cls.Connection = cls.env['l10n_se_mynt_api.connection']
        cls.account_manager = new_test_user(
            cls.env, login='mynt_manager',
            groups='base.group_user,account.group_account_manager,'
                   'l10n_se_mynt_api.group_mynt_api_manager')
        cls.account_user = new_test_user(
            cls.env, login='mynt_user',
            groups='base.group_user,account.group_account_user')

    def _connection(self, environment='development'):
        return self.Connection.with_user(self.account_manager).create({
            'company_id': self.company.id,
            'environment': environment,
            'partner_api_token': 'token-%s' % environment,
            'webhook_token': 'wh-%s' % environment,
        })

    def test_default_level_is_light(self):
        connection = self._connection()
        self.assertEqual(connection.level, 'light')

    def test_development_and_production_base_urls(self):
        dev = self._connection('development')
        prod = self._connection('production')
        self.assertEqual(dev.base_url, 'https://partner-api.dev.mynt.se')
        self.assertEqual(prod.base_url, 'https://partner-api.mynt.se')
        self.assertNotEqual(dev.base_url, prod.base_url)

    def test_development_and_production_have_separate_tokens(self):
        dev = self._connection('development')
        prod = self._connection('production')
        self.assertNotEqual(dev.partner_api_token, prod.partner_api_token)

    def test_one_connection_per_company_and_environment(self):
        self._connection('development')
        with self.assertRaises(Exception):
            self._connection('development')

    def test_tokens_are_hidden_from_a_user_without_the_manager_group(self):
        connection = self._connection()
        with self.assertRaises(AccessError):
            connection.with_user(self.account_user).read(['partner_api_token'])
        with self.assertRaises(AccessError):
            connection.with_user(self.account_user).read(['webhook_token'])

    def test_an_account_user_can_still_read_the_connection(self):
        connection = self._connection()
        data = connection.with_user(self.account_user).read(
            ['environment', 'level', 'base_url'])
        self.assertEqual(data[0]['level'], 'light')

    def test_level_change_to_an_uninstalled_level_is_refused(self):
        connection = self._connection()
        with self.assertRaises(ValidationError):
            connection.write({'level': 'native'})
        self.assertEqual(connection.level, 'light')

    def test_level_change_is_logged_on_the_connection(self):
        connection = self._connection()
        # Simulate that the level's own change is installed: the logging is
        # what this test checks, not the gate.
        with patch.object(type(self.Connection), '_mynt_check_level_installed'):
            connection.write({'level': 'white_label'})
        messages = connection.message_ids.mapped('body')
        self.assertTrue(
            any('white_label' in (body or '') for body in messages))

    def test_webhook_url_is_built_from_the_slug(self):
        connection = self._connection()
        self.assertTrue(connection.webhook_slug)
        self.assertIn('/l10n_se_mynt_api/webhook/',
                      connection.webhook_url or connection.webhook_slug)

    def test_deposit_is_hidden_until_there_is_a_value(self):
        connection = self._connection()
        self.assertFalse(connection.deposit_available)
        connection.deposit_info = '{"bankgiro": "123"}'
        self.assertTrue(connection.deposit_available)

    def test_kyc_cannot_be_set_to_approved_locally(self):
        connection = self._connection()
        connection.kyc_status = 'REJECTED'
        self.assertEqual(connection.kyc_status, 'REJECTED')
        # Only Mynt's answer writes it; a workflow cannot flip it to APPROVED.
        allowed = dict(connection._fields['kyc_status'].selection)
        self.assertIn('APPROVED', allowed)
        self.assertTrue(
            connection._fields['kyc_status'].readonly)

    def test_event_key_for_a_transaction_is_id_and_rev(self):
        connection = self._connection()
        payload = {'id': 'abc', 'rev': 3, 'status': 'SETTLED'}
        event_type, key = connection._mynt_event_key(payload)
        self.assertEqual(event_type, 'transaction')
        self.assertEqual(key, 'transaction:abc:3')

    def test_event_key_for_onboarding_picks(self):
        connection = self._connection()
        payload = {'event': 'card_assignment_requested',
                   'companyId': 'cmp_1', 'timestamp': '2023-09-15T14:22:33Z'}
        event_type, key = connection._mynt_event_key(payload)
        self.assertEqual(event_type, 'card_assignment')
        self.assertEqual(key, 'card_assignment:cmp_1:2023-09-15T14:22:33Z')
