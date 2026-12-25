# Copyright 2026 Vertel Sverige AB (https://vertel.se)
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl.html).

from odoo.exceptions import AccessError, ValidationError
from odoo.tests import tagged, TransactionCase


@tagged('post_install', '-at_install')
class TestKivraConnection(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env = cls.env(context=dict(cls.env.context, tracking_disable=True))
        cls.company = cls.env.ref('base.main_company')
        cls.Connection = cls.env['l10n_se_kivra.connection']
        cls.manager = cls.env['res.users'].create({
            'name': 'Kivra Manager', 'login': 'kivra_manager',
            'groups_id': [(6, 0, [
                cls.env.ref('base.group_user').id,
                cls.env.ref('l10n_se_kivra.group_kivra_connection_manager').id,
            ])]})
        cls.accountant = cls.env['res.users'].create({
            'name': 'Kivra Accountant', 'login': 'kivra_accountant',
            'groups_id': [(6, 0, [
                cls.env.ref('base.group_user').id,
                cls.env.ref('account.group_account_user').id,
            ])]})

    def _connection(self, **kw):
        vals = {
            'company_id': self.company.id,
            'environment': 'sandbox',
            'client_id': 'test-client',
            'client_secret': 'test-secret',
            'tenant_key': 'abcdef0123456789abcdef0123456789',
        }
        vals.update(kw)
        return self.Connection.create(vals)

    # ── 1.2 the model and the environment ──────────────────────────────

    def test_01_sandbox_connection_uses_the_sandbox_url(self):
        connection = self._connection()
        self.assertEqual(
            connection.base_url, 'https://sender.sandbox-api.kivra.com')

    def test_02_production_connection_uses_the_production_url(self):
        connection = self._connection(environment='production')
        self.assertEqual(
            connection.base_url, 'https://sender.api.kivra.com')

    def test_03_one_connection_per_company_and_environment(self):
        self._connection()
        with self.assertRaises(Exception), self.cr.savepoint():
            self._connection()
        # the other environment is a second connection
        production = self._connection(environment='production')
        self.assertTrue(production)

    def test_04_tenant_key_is_hexadecimal(self):
        with self.assertRaises(ValidationError):
            self._connection(tenant_key='not-hex-at-all')

    # ── 1.3 the group guards the credentials ──────────────────────────

    def test_05_accountant_cannot_read_the_secret(self):
        connection = self._connection()
        with self.assertRaises(AccessError):
            connection.with_user(self.accountant).read(['client_secret'])

    def test_06_manager_can_read_the_secret(self):
        connection = self._connection()
        secret = connection.with_user(self.manager).read(['client_secret'])
        self.assertEqual(secret[0]['client_secret'], 'test-secret')

    # ── 1.4 res.company ────────────────────────────────────────────────

    def test_07_company_finds_its_active_connection(self):
        connection = self._connection()
        self.assertEqual(
            self.company._kivra_connection(), connection)
        self.assertTrue(self.company._kivra_has_connection())
        connection.active = False
        self.assertFalse(self.company._kivra_has_connection())

    def test_08_no_connection_disables_the_method(self):
        self.assertFalse(self.company._kivra_has_connection())
        send = self.env['account.move.send']
        self.assertFalse(
            send._is_applicable_to_company('kivra', self.company))
