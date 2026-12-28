# Copyright 2026 Vertel Sverige AB (https://vertel.se)
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl.html).
"""Tasks 3.2–3.3: recipient matching and the ssn choice."""

from unittest.mock import patch

from odoo.tests import TransactionCase, tagged


@tagged('post_install', '-at_install')
class TestBilloRecipient(TransactionCase):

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
        cls.partner = cls.env['res.partner'].create({
            'name': 'Billo Customer', 'is_company': False,
            'company_id': cls.company.id})

    # ── 3.3 the identifier ────────────────────────────────────────────

    def test_01_no_ssn_means_no_identifier(self):
        """Without partner_ssn there is no ssn — the field does not exist."""
        self.assertFalse(self.partner._billo_identifier())

    def test_02_ssn_is_normalised_to_yyyy_mmdd_nnnn(self):
        if 'social_sec_nr' not in self.partner._fields:
            self.skipTest("partner_ssn is not installed")
        self.partner.sudo().social_sec_nr = '191212-1212'
        self.assertEqual(self.partner._billo_normalized_ssn(),
                         '191212121212')
        self.assertEqual(self.partner._billo_identifier(),
                         {'ssn': '191212121212'})

    def test_03_the_source_ssn_field_is_not_changed(self):
        if 'social_sec_nr' not in self.partner._fields:
            self.skipTest("partner_ssn is not installed")
        self.partner.sudo().social_sec_nr = '191212-1212'
        self.partner._billo_identifier()
        self.assertEqual(self.partner.sudo().social_sec_nr, '191212-1212')

    # ── 3.2 the match and the status ──────────────────────────────────

    def test_04_a_matching_recipient_sets_ok(self):
        if 'social_sec_nr' not in self.partner._fields:
            self.skipTest("partner_ssn is not installed")
        self.partner.sudo().social_sec_nr = '1912121212'
        with patch('requests.request') as request:
            request.side_effect = None
            class R:
                status_code = 200
                content = b'{}'
                def json(self):
                    return {'access_token': 't', 'expires_in': 28800}
            request.return_value = R()
            with patch.object(
                    self.env['l10n_se_billo.client'], 'match_ssn',
                    return_value=['191212121212']):
                matched = self.partner._billo_match(self.connection)
        self.assertEqual(matched, {'ssn': '191212121212'})
        self.assertEqual(self.partner.billo_recipient_status, 'ok')

    def test_05_an_unmatched_recipient_sets_not_matched(self):
        if 'social_sec_nr' not in self.partner._fields:
            self.skipTest("partner_ssn is not installed")
        self.partner.sudo().social_sec_nr = '1912121212'
        with patch.object(
                self.env['l10n_se_billo.client'], 'match_ssn',
                return_value=[]):
            matched = self.partner._billo_match(self.connection)
        self.assertFalse(matched)
        self.assertEqual(self.partner.billo_recipient_status,
                         'not_matched')
