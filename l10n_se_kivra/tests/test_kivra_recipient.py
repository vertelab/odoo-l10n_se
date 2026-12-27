# Copyright 2026 Vertel Sverige AB (https://vertel.se)
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl.html).

from unittest.mock import patch

from odoo.tests import tagged, TransactionCase

from ..models.l10n_se_kivra_client import KivraError  # noqa: F401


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
class TestKivraRecipient(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env = cls.env(context=dict(cls.env.context, tracking_disable=True))
        cls.company = cls.env.ref('base.main_company')
        cls.connection = cls.env['l10n_se_kivra.connection'].create({
            'company_id': cls.company.id, 'environment': 'sandbox',
            'client_id': 'cid', 'client_secret': 'secret',
            'tenant_key': 'abcdef0123456789abcdef0123456789'})
        cls.partner = cls.env['res.partner'].create({
            'name': 'Kivra Person', 'email': 'person@example.com',
            'is_company': False})

    def _requests(self, matched_emails=(), matched_ssns=()):
        def request(method, url, data=None, **kwargs):
            if url.endswith('/v1/auth'):
                return FakeResponse(200, {
                    'access_token': 'tok', 'expires_in': 28800})
            if url.endswith('/usermatch/verified_email'):
                return FakeResponse(200, {'list': list(matched_emails)})
            if url.endswith('/usermatch/ssn'):
                return FakeResponse(200, {'list': list(matched_ssns)})
            return FakeResponse(200, {'list': []})
        return request

    # ── 3.2 the check button and the status field ──────────────────────

    def test_01_email_match_sets_status_ok(self):
        with patch('requests.request', side_effect=self._requests(
                matched_emails=['person@example.com'])):
            self.partner.action_kivra_check()
        self.assertEqual(self.partner.kivra_recipient_status, 'ok')
        self.assertEqual(self.partner.kivra_recipient_identifier, 'email')

    def test_02_unverified_email_is_not_matched(self):
        with patch('requests.request', side_effect=self._requests()):
            self.partner.action_kivra_check()
        self.assertEqual(self.partner.kivra_recipient_status, 'not_matched')

    # ── 3.3 identifier choice ──────────────────────────────────────────

    def test_03_email_wins_when_both_exist(self):
        if 'social_sec_nr' not in self.env['res.partner']._fields:
            self.skipTest('partner_ssn is not installed')
        self.partner.social_sec_nr = '19800101-1234'
        self.assertEqual(self.partner._kivra_identifier(),
                         {'email': 'person@example.com'})

    def test_04_ssn_is_normalized_without_touching_the_source(self):
        if 'social_sec_nr' not in self.env['res.partner']._fields:
            self.skipTest('partner_ssn is not installed')
        partner = self.env['res.partner'].create({
            'name': 'SSN Person', 'is_company': False,
            'social_sec_nr': '19800101-1234'})
        self.assertEqual(partner._kivra_identifier(),
                         {'ssn': '198001011234'})
        self.assertEqual(partner.social_sec_nr, '19800101-1234')

    def test_05_ssn_is_used_when_there_is_no_email(self):
        if 'social_sec_nr' not in self.env['res.partner']._fields:
            self.skipTest('partner_ssn is not installed')
        partner = self.env['res.partner'].create({
            'name': 'SSN Only', 'is_company': False,
            'social_sec_nr': '19800101-1234'})
        with patch('requests.request', side_effect=self._requests(
                matched_ssns=['198001011234'])):
            matched = partner._kivra_match(self.connection)
        self.assertEqual(matched, {'ssn': '198001011234'})
        self.assertEqual(partner.kivra_recipient_status, 'ok')

    def test_06_no_identifier_gives_empty_match(self):
        partner = self.env['res.partner'].create({
            'name': 'Nobody', 'is_company': False})
        self.assertEqual(partner._kivra_identifier(), {})
        self.assertEqual(partner._kivra_match(self.connection), {})
