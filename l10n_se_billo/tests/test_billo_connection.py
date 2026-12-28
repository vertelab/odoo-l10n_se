# Copyright 2026 Vertel Sverige AB (https://vertel.se)
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl.html).
"""Task 1.2, 1.3 and 1.4: the connection, its credentials and the delivery."""


from odoo.exceptions import AccessError, ValidationError
from odoo.tests import TransactionCase, tagged
from odoo.tools import mute_logger


@tagged('post_install', '-at_install')
class TestBilloConnection(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env = cls.env(context=dict(cls.env.context, tracking_disable=True))
        cls.company = cls.env.ref('base.main_company')
        cls.Connection = cls.env['l10n_se_billo.connection']

    def _connection(self, environment='sandbox', **kwargs):
        values = {
            'company_id': self.company.id,
            'environment': environment,
            'client_id': 'cid', 'client_secret': 'secret',
            'tenant_key': 'abcdef01-2345-6789-abcd-ef0123456789',
            'payment_method': '1', 'account': '123-4567',
        }
        values.update(kwargs)
        return self.Connection.create(values)

    # ── 1.2 environments ───────────────────────────────────────────────

    def test_01_sandbox_uses_the_sandbox_urls(self):
        connection = self._connection('sandbox')
        self.assertEqual(connection.base_url,
                         'https://sandbox-sender-api.billo.life')
        self.assertEqual(connection.identity_url,
                         'https://sandbox-identity.billo.life')

    def test_02_production_uses_the_production_urls(self):
        connection = self._connection('production')
        self.assertEqual(connection.base_url,
                         'https://sender-api.billo.life')
        self.assertEqual(connection.identity_url,
                         'https://identity.billo.life')

    def test_03_one_connection_per_environment(self):
        self._connection('sandbox')
        with self.assertRaises(Exception),\
                mute_logger('odoo.sql_db'), self.cr.savepoint():
            self._connection('sandbox', client_id='other')

    def test_04_tenant_key_is_lower_case(self):
        with self.assertRaises(ValidationError):
            self._connection('sandbox', tenant_key='ABCDEF01-2345')

    # ── 1.3 credentials are protected ─────────────────────────────────

    def test_05_biller_cannot_read_the_secrets(self):
        connection = self._connection('sandbox')
        biller = self.env['res.users'].create({
            'name': 'Billo Biller', 'login': 'billo_biller',
            'groups_id': [(6, 0, [
                self.env.ref('base.group_user').id,
                self.env.ref('account.group_account_user').id])],
        })
        with self.assertRaises(AccessError):
            connection.with_user(biller).read(['client_secret'])
        with self.assertRaises(AccessError):
            connection.with_user(biller).read(['tenant_key'])

    def test_06_manager_can_read_the_secrets(self):
        connection = self._connection('sandbox')
        manager = self.env['res.users'].create({
            'name': 'Billo Manager', 'login': 'billo_manager',
            'groups_id': [(6, 0, [
                self.env.ref('base.group_user').id,
                self.env.ref('l10n_se_billo.group_billo_connection_manager').id])],
        })
        values = connection.with_user(manager).read(['client_secret'])
        self.assertEqual(values[0]['client_secret'], 'secret')

    # ── 1.4 the delivery ──────────────────────────────────────────────

    def test_07_a_delivery_is_stored_per_invoice(self):
        connection = self._connection('sandbox')
        move = self.env['account.move']
        self.assertTrue(self.env['l10n_se_billo.delivery']._fields)
        delivery = self.env['l10n_se_billo.delivery'].create({
            'connection_id': connection.id,
            'payload_json': '{"subject": "x"}',
            'state': 'draft'})
        self.assertTrue(delivery.payload_hash)
        self.assertEqual(delivery.environment, 'sandbox')

    def test_08_payload_hash_changes_with_the_payload(self):
        Delivery = self.env['l10n_se_billo.delivery']
        self.assertNotEqual(Delivery.make_hash('{"a": 1}'),
                            Delivery.make_hash('{"a": 2}'))
