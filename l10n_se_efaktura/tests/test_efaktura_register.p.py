# Copyright 2026 Vertel Sverige AB (https://vertel.se)
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl.html).
"""Tasks 2.1–2.5: the recipient address and the address register."""

import datetime

from odoo.tests import TransactionCase, tagged

SEAL_KEY = '1234567890ABCDEF1234567890ABCDEF'


@tagged('post_install', '-at_install')
class TestEfakturaRegister(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env = cls.env(context=dict(cls.env.context, tracking_disable=True))
        cls.company = cls.env.company
        cls.connection = cls.env['l10n_se_efaktura.connection'].create({
            'company_id': cls.company.id, 'environment': 'test',
            'agreement_bgnr': '0001212121', 'seal_key': SEAL_KEY,
            'registry_validity_days': 30})
        cls.partner = cls.env['res.partner'].create({
            'name': 'Anna Andersson', 'is_company': False,
            'efaktura_bank_id': 'SEB', 'efaktura_personnummer': '198501012345'})

    # ── 2.1 the address on the partner ────────────────────────────────

    def test_01_the_address_is_set_on_the_partner(self):
        self.assertEqual(self.partner.efaktura_bank_id, 'SEB')
        self.assertEqual(self.partner.efaktura_bank_code, '5000')
        self.assertEqual(self.partner.efaktura_personnummer, '198501012345')
        self.assertTrue(self.partner._efaktura_has_address())

    def test_02_the_address_is_not_verified_by_default(self):
        self.assertEqual(self.partner.efaktura_address_verified,
                         'not_verified')
        self.partner.efaktura_address_verified = 'ok'
        self.assertEqual(self.partner.efaktura_address_verified, 'ok')

    def test_03_a_lookup_never_changes_the_address(self):
        partner = self.env['res.partner'].create({
            'name': 'Berit Berg', 'is_company': False,
            'efaktura_bank_id': 'SHB', 'efaktura_personnummer': '197001014321'})
        before = (partner.efaktura_bank_id, partner.efaktura_bank_code,
                  partner.efaktura_personnummer)
        partner._efaktura_registry_lookup(connection=self.connection)
        after = (partner.efaktura_bank_id, partner.efaktura_bank_code,
                 partner.efaktura_personnummer)
        self.assertEqual(before, after)

    # ── 2.2 the three outcomes ────────────────────────────────────────

    def test_04_a_notification_in_the_own_register_gives_yes(self):
        self.env['l10n_se_efaktura.notification']._import_row(
            self.company, '198501012345', bank_id='SEB', bank_code='5000')
        self.partner._efaktura_registry_lookup(connection=self.connection)
        self.assertEqual(self.partner.efaktura_registry_status, 'ja')
        self.assertEqual(self.partner.efaktura_registry_source, 'own')
        self.assertTrue(self.partner.efaktura_registry_checked_at)

    def test_05_a_removal_in_the_own_register_gives_no(self):
        self.env['l10n_se_efaktura.notification']._import_row(
            self.company, '198501012345', state='removed')
        self.partner._efaktura_registry_lookup(connection=self.connection)
        self.assertEqual(self.partner.efaktura_registry_status, 'nej')

    def test_06_nothing_known_gives_unknown(self):
        self.partner._efaktura_registry_lookup(connection=self.connection)
        self.assertEqual(self.partner.efaktura_registry_status, 'okant')

    # ── 2.3 the validity period ───────────────────────────────────────

    def test_07_an_expired_yes_is_not_reused(self):
        self.env['l10n_se_efaktura.notification']._import_row(
            self.company, '198501012345')
        old = fields_now() - datetime.timedelta(days=40)
        self.partner.write({
            'efaktura_registry_status': 'ja',
            'efaktura_registry_source': 'own',
            'efaktura_registry_checked_at': old})
        # The row is gone, so a new lookup must not answer `ja`.
        self.env['l10n_se_efaktura.notification'].search([
            ('partner_id', '=', self.partner.id)]).unlink()
        self.assertFalse(self.partner._efaktura_registry_is_fresh(30))
        self.partner._efaktura_registry_lookup(connection=self.connection)
        self.assertEqual(self.partner.efaktura_registry_status, 'okant')

    def test_08_a_fresh_yes_is_reused(self):
        self.partner.write({
            'efaktura_registry_status': 'ja',
            'efaktura_registry_source': 'own',
            'efaktura_registry_checked_at': fields_now()})
        self.assertTrue(self.partner._efaktura_registry_is_fresh(30))

    # ── 2.4 the CAR adapter ───────────────────────────────────────────

    def test_09_the_car_adapter_is_inactive_when_not_configured(self):
        self.assertFalse(self.connection.car_active)
        self.assertEqual(
            self.env['l10n_se_efaktura.register'].lookup(
                self.connection, self.partner), 'okant')

    def test_10_a_configured_car_adapter_answers(self):
        from unittest.mock import patch

        class Answer:
            status_code = 200

            @staticmethod
            def json():
                return {'answer': 'ja'}

        self.connection.write({'car_endpoint': 'https://car.example.test/v1',
                               'car_token': 'token'})
        self.assertTrue(self.connection.car_active)
        with patch('requests.post', return_value=Answer()) as post:
            outcome = self.connection._efaktura_car_lookup(self.partner)
        self.assertEqual(outcome, 'ja')
        post.assert_called_once()
        self.assertIn('personnummer', post.call_args[1]['json'])

    def test_11_a_car_failure_is_unknown_not_yes(self):
        from unittest.mock import patch
        self.connection.write({'car_endpoint': 'https://car.example.test/v1',
                               'car_token': 'token'})
        with patch('requests.post', side_effect=OSError('no network')):
            outcome = self.connection._efaktura_car_lookup(self.partner)
        self.assertEqual(outcome, 'okant')

    def test_12_the_car_answer_is_stored_with_a_timestamp(self):
        from unittest.mock import patch

        class Answer:
            status_code = 200

            @staticmethod
            def json():
                return {'answer': 'nej'}

        self.connection.write({'car_endpoint': 'https://car.example.test/v1',
                               'car_token': 'token'})
        with patch('requests.post', return_value=Answer()):
            self.partner._efaktura_registry_lookup(connection=self.connection)
        self.assertEqual(self.partner.efaktura_registry_status, 'nej')
        self.assertEqual(self.partner.efaktura_registry_source, 'car')
        self.assertTrue(self.partner.efaktura_registry_checked_at)

    # ── 2.5 the own register import ───────────────────────────────────

    def test_13_a_notified_partner_gets_yes_with_the_source_own(self):
        self.env['l10n_se_efaktura.notification']._import_row(
            self.company, '198501012345')
        self.partner._efaktura_registry_lookup(connection=self.connection)
        self.assertEqual(self.partner.efaktura_registry_status, 'ja')
        self.assertEqual(self.partner.efaktura_registry_source, 'own')


def fields_now():
    return datetime.datetime.now().replace(microsecond=0)
