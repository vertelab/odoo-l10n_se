# -*- coding: utf-8 -*-
# Copyright 2026 Vertel Sverige AB (https://vertel.se)
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl.html).
"""Light is the default level: Mynt owns login, cards and their life."""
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


class TestMyntApiLight(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        cls.Connection = cls.env['l10n_se_mynt_api.connection']
        cls.connection = cls.Connection.create({
            'company_id': cls.company.id,
            'environment': 'development',
            'partner_api_token': 'secret',
            'webhook_token': 'hook',
        })

    def _person(self, name, role, **vals):
        return self.env['res.partner'].create(dict(
            {'name': name, 'mynt_role': role}, **vals))

    # ── Default level and what it owns ───────────────────────────────

    def test_a_new_connection_is_light(self):
        self.assertEqual(self.connection.level, 'light')
        self.assertTrue(self.connection.is_light)

    def test_light_says_mynt_owns_the_interface(self):
        # The note is translated, so the check is on the facts it carries:
        # the three things Mynt owns are named, and it is a responsibility.
        note = (self.connection.level_note or '').lower()
        self.assertTrue(note)
        self.assertIn('sca', note)
        self.assertIn('3ds', note)
        self.assertIn('mynt', note)

    def test_mynt_app_url_follows_the_environment(self):
        self.assertEqual(self.connection.mynt_app_url,
                         'https://app.dev.mynt.com')
        prod = self.Connection.create({
            'company_id': self.company.id,
            'environment': 'production',
        })
        self.assertEqual(prod.mynt_app_url, 'https://app.mynt.com')

    # ── Invitations (L2) ─────────────────────────────────────────────

    def test_invitation_sets_invited_at(self):
        self._person('Boss', 'ADMIN', mynt_person_id='per_1',
                     mynt_external_id='ext-boss')
        with patch.object(http_requests(), 'request',
                          return_value=FakeResponse(204, {})) as mocked:
            self.connection.action_mynt_send_invitations()
        partner = self.env['res.partner'].search(
            [('mynt_person_id', '=', 'per_1')], limit=1)
        self.assertTrue(partner.mynt_invited_at)
        args, _kwargs = mocked.call_args
        self.assertEqual(args[1], 'https://partner-api.dev.mynt.se'
                                 '/v1/people/ext-boss/invite')

    def test_repeated_invitation_does_not_create_a_second_person(self):
        self._person('Boss', 'ADMIN', mynt_person_id='per_1',
                     mynt_external_id='ext-boss')
        people_before = self.env['res.partner'].search_count([])
        with patch.object(http_requests(), 'request',
                          return_value=FakeResponse(204, {})) as mocked:
            self.connection.action_mynt_send_invitations()
            self.connection.action_mynt_invite_again()
        # Two invitations, the same person, no POST /v1/people at all.
        self.assertEqual(mocked.call_count, 2)
        paths = [call.args[1] for call in mocked.call_args_list]
        self.assertTrue(all(path.endswith('/invite') for path in paths))
        self.assertEqual(self.env['res.partner'].search_count([]),
                         people_before)

    def test_a_person_without_a_mynt_id_cannot_be_invited(self):
        self._person('Boss', 'ADMIN')
        with patch.object(http_requests(), 'request') as mocked:
            with self.assertRaises(UserError):
                self.connection.action_mynt_send_invitations()
        mocked.assert_not_called()

    def test_no_admin_is_refused_before_the_invitation(self):
        self._person('Anna', 'CARD_HOLDER', mynt_person_id='per_2',
                     mynt_external_id='ext-anna')
        with self.assertRaises(ValidationError):
            self.connection._mynt_check_one_admin(
                self.connection._mynt_all_roles())

    # ── The Light gate (L1, task 2.5) ────────────────────────────────

    def test_ordering_a_card_on_light_is_refused_before_the_call(self):
        with patch.object(http_requests(), 'request') as mocked:
            with self.assertRaises(UserError) as caught:
                self.connection.action_mynt_order_card()
        mocked.assert_not_called()
        # The refusal names where cards are handled (the app URL).
        self.assertIn(self.connection.mynt_app_url, str(caught.exception))

    def test_activating_a_card_on_light_is_refused(self):
        with patch.object(http_requests(), 'request') as mocked:
            with self.assertRaises(UserError):
                self.connection.action_mynt_activate_card()
        mocked.assert_not_called()

    def test_sensitive_card_data_on_light_is_refused(self):
        with patch.object(http_requests(), 'request') as mocked:
            with self.assertRaises(UserError):
                self.connection.action_mynt_reveal_card_data()
        mocked.assert_not_called()

    def test_the_gate_is_light_only(self):
        # Simulate that the Native change is installed: on that level the
        # gate must not fire (the native module owns the behaviour).
        with patch.object(type(self.Connection), '_mynt_check_level_installed'):
            self.connection.write({'level': 'native'})
        with self.assertRaises(UserError) as caught:
            self.connection.action_mynt_order_card()
        self.assertIn('l10n_se_mynt_api_native', str(caught.exception))

    # ── Prices are the end customer's list price (L5) ────────────────

    def test_light_price_note_names_the_source_and_the_date(self):
        note = self.connection.light_price_note or ''
        # Source and date are the facts; the wording is translated.
        self.assertIn('mynt.com/foretagskort/priser', note)
        self.assertIn('2026-12-23', note)
        self.assertIn('49 kr', note)
        self.assertIn('0 kr', note)
        self.assertIn('enterprise', note.lower())
