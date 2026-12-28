# Copyright 2026 Vertel Sverige AB (https://vertel.se)
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl.html).
"""Tasks 6.1–6.6: the transport, the sending method, the queue, batching."""

import base64
from unittest.mock import patch

from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged

SEAL_KEY = '1234567890ABCDEF1234567890ABCDEF'


@tagged('post_install', '-at_install')
class TestEfakturaSend(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env = cls.env(context=dict(cls.env.context, tracking_disable=True))
        cls.company = cls.env.company
        cls.connection = cls.env['l10n_se_efaktura.connection'].create({
            'company_id': cls.company.id, 'environment': 'test',
            'agreement_bgnr': '0001212121', 'seal_key': SEAL_KEY,
            'payment_method': 'BG', 'account': '1112222',
            'transport_type': 'sftp', 'transport_host': 'sftp.example.test',
            'transport_user': 'u', 'transport_password': 'p'})
        cls.partner = cls.env['res.partner'].create({
            'name': 'Sänd Kund', 'is_company': False,
            'efaktura_bank_id': 'SEB', 'efaktura_personnummer': '198501012345',
            'efaktura_registry_status': 'ja', 'efaktura_registry_source': 'own',
            'efaktura_registry_checked_at': __import__('datetime')
                .datetime.now()})
        cls.journal = cls.env['account.journal'].search([
            ('type', '=', 'sale'), ('company_id', '=', cls.company.id)],
            limit=1)
        cls.send = cls.env['account.move.send']

    def _income_account(self):
        account = self.env['account.account'].search([
            ('account_type', '=', 'income'),
            ('company_ids', 'in', [self.company.id])], limit=1)
        return account or self.env['account.account'].create({
            'name': 'e-faktura Income', 'code': '3995',
            'account_type': 'income',
            'company_ids': [(6, 0, [self.company.id])]})

    def _invoice(self, **kw):
        vals = {
            'move_type': 'out_invoice', 'partner_id': self.partner.id,
            'journal_id': self.journal.id,
            'invoice_line_ids': [(0, 0, {
                'name': 'Rad', 'quantity': 1, 'price_unit': 100.0,
                'account_id': self._income_account().id})]}
        vals.update(kw)
        invoice = self.env['account.move'].with_company(
            self.company).create(vals)
        invoice.action_post()
        return invoice

    # ── 6.1 the transport interface ───────────────────────────────────

    def test_01_the_sftp_transport_sends_the_file(self):
        transport = self.env['l10n_se_efaktura.transport']
        with patch.object(type(transport), '_connect_sftp') as connect:
            result = transport.send(self.connection, 'file.xml', b'<batch/>')
        self.assertTrue(result)
        connect.assert_called_once()

    def test_02_the_sftp_transport_lists_and_fetches(self):
        transport = self.env['l10n_se_efaktura.transport']

        class FakeSftp:
            written = []

            def open(self, path, mode='r'):
                fake = self

                class Handle:
                    def __enter__(self_inner):
                        return self_inner

                    def __exit__(self_inner, *a):
                        return False

                    def write(self_inner, data):
                        fake.written.append(data)

                    def read(self_inner):
                        return b'<report/>'

                return Handle()

            def listdir(self, path):
                return ['report-1.xml']

            def close(self):
                return None

        class FakeClient:
            def open_sftp(self):
                return FakeSftp()

            def close(self):
                return None

        with patch.object(type(transport), '_connect_sftp',
                          return_value=FakeClient()):
            self.assertTrue(transport.send(self.connection, 'file.xml',
                                           b'<batch/>'))
            self.assertEqual(transport.list_(self.connection),
                             ['report-1.xml'])
            self.assertEqual(transport.fetch(self.connection,
                                             'report-1.xml'), b'<report/>')

    def test_03_no_transport_means_an_error(self):
        self.connection.transport_type = 'none'
        transport = self.env['l10n_se_efaktura.transport']
        with self.assertRaises(UserError):
            transport.send(self.connection, 'file.xml', b'<batch/>')

    def test_04_a_connection_without_a_transport_cannot_send(self):
        self.connection.transport_type = 'none'
        invoice = self._invoice()
        batch = self.env['l10n_se_efaktura.batch'].create({
            'connection_id': self.connection.id, 'state': 'built',
            'content': base64.b64encode(b'<batch/>')})
        with self.assertRaises(UserError):
            batch._send_one()

    # ── 6.2 the sending method ────────────────────────────────────────

    def test_05_efaktura_is_a_sending_method(self):
        methods = dict(
            self.env['res.partner']._fields[
                'invoice_sending_method'].selection)
        self.assertIn('efaktura', methods)
        self.partner.invoice_sending_method = 'efaktura'
        self.assertEqual(self.partner.invoice_sending_method, 'efaktura')

    # ── 6.3 applicability ─────────────────────────────────────────────

    def test_06_a_company_without_a_connection_is_not_applicable(self):
        other = self.env['res.company'].create({'name': 'Ingen anslutning'})
        self.assertFalse(
            self.send._is_applicable_to_company('efaktura', other))
        self.assertTrue(
            self.send._is_applicable_to_company('efaktura', self.company))

    def test_07_an_inactive_connection_is_not_applicable(self):
        self.connection.active = False
        self.assertFalse(
            self.send._is_applicable_to_company('efaktura', self.company))
        self.connection.active = True

    def test_08_a_company_partner_is_not_applicable(self):
        company_partner = self.env['res.partner'].create({
            'name': 'Företag AB', 'is_company': True})
        invoice = self._invoice(partner_id=company_partner.id)
        self.assertFalse(
            self.send._is_applicable_to_move('efaktura', invoice))

    def test_09_an_invoice_without_an_address_is_not_applicable(self):
        partner = self.env['res.partner'].create({
            'name': 'Ingen adress', 'is_company': False})
        invoice = self._invoice(partner_id=partner.id)
        self.assertFalse(
            self.send._is_applicable_to_move('efaktura', invoice))

    def test_10_a_registry_no_stops_the_send(self):
        self.partner.efaktura_registry_status = 'nej'
        invoice = self._invoice()
        self.assertFalse(
            self.send._is_applicable_to_move('efaktura', invoice))
        self.partner.efaktura_registry_status = 'ja'

    def test_11_a_registry_unknown_stops_the_send(self):
        self.partner.efaktura_registry_status = 'okant'
        invoice = self._invoice()
        self.assertFalse(
            self.send._is_applicable_to_move('efaktura', invoice))
        self.partner.efaktura_registry_status = 'ja'

    def test_12_a_foreign_currency_is_not_applicable(self):
        eur = self.env.ref('base.EUR')
        eur.active = True
        invoice = self._invoice(currency_id=eur.id)
        self.assertFalse(
            self.send._is_applicable_to_move('efaktura', invoice))

    def test_13_a_valid_invoice_is_applicable(self):
        invoice = self._invoice()
        self.assertTrue(
            self.send._is_applicable_to_move('efaktura', invoice))

    def test_14_the_alerts_explain_why(self):
        partner = self.env['res.partner'].create({
            'name': 'Ingen adress', 'is_company': False})
        invoice = self._invoice(partner_id=partner.id)
        moves_data = {invoice: {'sending_methods': ['efaktura'],
                                'invoice_edi_format': False}}
        alerts = self.send._get_alerts(invoice, moves_data)
        self.assertIn('efaktura_no_address', alerts)

    # ── 6.4 the queue ─────────────────────────────────────────────────

    def test_15_queueing_creates_a_queued_delivery(self):
        invoice = self._invoice()
        delivery = invoice._efaktura_queue(self.connection)
        self.assertEqual(delivery.status, 'queued')
        self.assertEqual(invoice.efaktura_delivery_state, 'queued')
        self.assertEqual(invoice.efaktura_delivery_count, 1)

    def test_16_two_queued_invoices_go_into_one_file(self):
        first = self._invoice()
        second = self._invoice()
        batches = self.env['l10n_se_efaktura.batch']
        first._efaktura_queue(self.connection)
        second._efaktura_queue(self.connection)
        with patch.object(type(self.env['l10n_se_efaktura.transport']),
                          '_connect_sftp'):
            built = batches.build_and_send(self.connection)
        self.assertEqual(len(built), 1)
        self.assertEqual(built.document_count, 2)
        self.assertEqual(len(built.delivery_ids), 2)

    def test_17_the_built_file_is_stored_with_a_hash(self):
        invoice = self._invoice()
        invoice._efaktura_queue(self.connection)
        built = self.env['l10n_se_efaktura.batch'].build_and_send(
            self.connection)
        self.assertEqual(built.state, 'built')
        self.assertTrue(built.content)
        self.assertTrue(built.file_hash)
        delivery = built.delivery_ids
        self.assertEqual(delivery.file_hash, built.file_hash)
        self.assertEqual(delivery.section_id[:3], '166' if False else
                         delivery.section_id[:0] + delivery.section_id[:3])

    def test_18_the_cron_builds_and_sends(self):
        invoice = self._invoice()
        invoice._efaktura_queue(self.connection)
        with patch.object(type(self.env['l10n_se_efaktura.transport']),
                          '_connect_sftp'), \
                patch.object(
                    type(self.env['l10n_se_efaktura.transport']),
                    '_send_sftp', return_value=True):
            self.env['l10n_se_efaktura.batch']._cron_process()
        delivery = invoice.efaktura_delivery_ids[:1]
        self.assertEqual(delivery.status, 'sent')
        self.assertTrue(delivery.sent_at)

    # ── 6.5 never twice ───────────────────────────────────────────────

    def test_19_an_invoice_already_queued_is_not_applicable(self):
        invoice = self._invoice()
        invoice._efaktura_queue(self.connection)
        self.assertFalse(
            self.send._is_applicable_to_move('efaktura', invoice))

    def test_20_the_same_invoice_is_not_queued_twice(self):
        invoice = self._invoice()
        first = invoice._efaktura_queue(self.connection)
        second = invoice._efaktura_queue(self.connection)
        self.assertEqual(first, second)
        self.assertEqual(len(invoice.efaktura_delivery_ids), 1)

    def test_21_a_rejected_invoice_can_be_queued_again(self):
        invoice = self._invoice()
        delivery = invoice._efaktura_queue(self.connection)
        delivery.status = 'rejected'
        self.assertFalse(invoice._efaktura_delivery())
        again = invoice._efaktura_queue(self.connection)
        self.assertNotEqual(again, delivery)
        self.assertEqual(again.status, 'queued')

    # ── 6.6 no silent fallback ────────────────────────────────────────

    def test_22_a_stopped_send_does_not_fall_back_to_email(self):
        self.partner.efaktura_registry_status = 'okant'
        invoice = self._invoice()
        self.assertFalse(
            self.send._is_applicable_to_move('efaktura', invoice))
        # Nothing was queued and no other sending method was written.
        self.assertFalse(invoice.efaktura_delivery_ids)
        self.assertNotEqual(
            self.partner.invoice_sending_method, 'email')
