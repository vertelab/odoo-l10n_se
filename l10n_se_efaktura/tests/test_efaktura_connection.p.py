# Copyright 2026 Vertel Sverige AB (https://vertel.se)
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl.html).
"""Tasks 1.2, 1.3 and 2.2: the connection, its secrets and the register."""

from odoo.exceptions import AccessError, ValidationError
from odoo.tests import TransactionCase, tagged

SEAL_KEY = '1234567890ABCDEF1234567890ABCDEF'


@tagged('post_install', '-at_install')
class TestEfakturaConnection(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env = cls.env(context=dict(cls.env.context, tracking_disable=True))
        cls.company = cls.env.company
        cls.connection = cls.env['l10n_se_efaktura.connection'].create({
            'company_id': cls.company.id, 'environment': 'test',
            'agreement_bgnr': '0001212121', 'customer_no': 'K12345',
            'seal_key': SEAL_KEY, 'payment_method': 'BG',
            'account': '1112222', 'transport_type': 'sftp',
            'transport_host': 'sftp.example.test',
            'transport_user': 'user', 'transport_password': 'secret'})

    # ── 1.2 the connection ────────────────────────────────────────────

    def test_01_a_test_connection_marks_the_file_t(self):
        self.assertEqual(self.connection.status_marker, 'T')

    def test_02_a_production_connection_marks_the_file_p(self):
        production = self.env['l10n_se_efaktura.connection'].create({
            'company_id': self.company.id, 'environment': 'production',
            'agreement_bgnr': '0001212122'})
        self.assertEqual(production.status_marker, 'P')

    def test_03_one_connection_per_company_and_environment(self):
        from odoo.tools import mute_logger
        with mute_logger('odoo.sql_db'), self.cr.savepoint():
            with self.assertRaises(Exception):
                self.env['l10n_se_efaktura.connection'].create({
                    'company_id': self.company.id, 'environment': 'test'})

    def test_04_the_agreement_bankgiro_is_ten_digits(self):
        with self.assertRaises(ValidationError):
            self.connection.agreement_bgnr = '12345'
        self.connection.agreement_bgnr = '0001212121'

    def test_05_the_seal_key_length_follows_the_method(self):
        with self.assertRaises(ValidationError):
            self.connection.write({
                'seal_method': 'hmac', 'seal_key': 'too-short'})
        self.connection.write({
            'seal_method': 'nexus',
            'seal_key': '123456789012345678901234567890123456'})
        with self.assertRaises(ValidationError):
            self.connection.write({'seal_key': '1234'})

    def test_06_a_connection_without_a_seal_has_no_seal(self):
        self.assertTrue(self.connection._efaktura_has_seal())
        self.connection.seal_key = False
        self.assertFalse(self.connection._efaktura_has_seal())

    # ── 1.3 the secrets are protected ─────────────────────────────────

    def test_07_a_bookkeeper_cannot_read_the_secrets(self):
        bookkeeper = self.env['res.users'].create({
            'name': 'e-faktura Bookkeeper', 'login': 'efaktura_book',
            'groups_id': [(6, 0, [
                self.env.ref('base.group_user').id,
                self.env.ref('account.group_account_user').id])]})
        connection = self.connection.with_user(bookkeeper)
        with self.assertRaises(AccessError):
            connection.read(['seal_key'])
        with self.assertRaises(AccessError):
            connection.read(['transport_password'])

    def test_08_a_manager_can_read_the_secrets(self):
        manager = self.env['res.users'].create({
            'name': 'e-faktura Manager', 'login': 'efaktura_mgr',
            'groups_id': [(6, 0, [
                self.env.ref('base.group_user').id,
                self.env.ref('l10n_se_efaktura.'
                             'group_efaktura_connection_manager').id])]})
        connection = self.connection.with_user(manager)
        values = connection.read(['seal_key', 'transport_password'])[0]
        self.assertEqual(values['seal_key'], SEAL_KEY)
        self.assertEqual(values['transport_password'], 'secret')

    # ── 2.4 the CAR adapter ───────────────────────────────────────────

    def test_09_an_unconfigured_car_adapter_makes_no_call(self):
        from unittest.mock import patch
        partner = self.env['res.partner'].create({
            'name': 'CAR Customer', 'is_company': False,
            'efaktura_personnummer': '191212121212'})
        self.assertFalse(self.connection.car_active)
        with patch('requests.post') as post:
            outcome = self.connection._efaktura_car_lookup(partner)
        self.assertEqual(outcome, 'okant')
        post.assert_not_called()

    def test_10_unknown_stops_the_send_not_assumed_yes(self):
        partner = self.env['res.partner'].create({
            'name': 'Unknown Customer', 'is_company': False,
            'efaktura_personnummer': '191212121212'})
        partner._efaktura_registry_lookup(connection=self.connection)
        self.assertEqual(partner.efaktura_registry_status, 'okant')
