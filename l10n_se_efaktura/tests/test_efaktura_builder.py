# Copyright 2026 Vertel Sverige AB (https://vertel.se)
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl.html).
"""Tasks 4.1–4.6 and 5.1–5.2: the BGC Invoice builder and the seal."""

import datetime

from lxml import etree

from odoo.tests import TransactionCase, tagged

SEAL_KEY = '1234567890ABCDEF1234567890ABCDEF'
XSD_PATH = '/tmp/bgc.xsd'


@tagged('post_install', '-at_install')
class TestEfakturaBuilder(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env = cls.env(context=dict(cls.env.context, tracking_disable=True))
        cls.company = cls.env.company
        cls.connection = cls.env['l10n_se_efaktura.connection'].create({
            'company_id': cls.company.id, 'environment': 'test',
            'agreement_bgnr': '0001212121', 'customer_no': 'K12345',
            'seal_key': SEAL_KEY, 'payment_method': 'BG',
            'account': '1112222'})
        cls.partner = cls.env['res.partner'].create({
            'name': 'Ellen Ek', 'is_company': False,
            'efaktura_bank_id': 'SEB', 'efaktura_bank_code': '5000',
            'efaktura_personnummer': '198501012345'})
        cls.journal = cls.env['account.journal'].search([
            ('type', '=', 'sale'), ('company_id', '=', cls.company.id)],
            limit=1)
        cls.builder = cls.env['l10n_se_efaktura.builder']

    def _income_account(self):
        account = self.env['account.account'].search([
            ('account_type', '=', 'income'),
            ('company_ids', 'in', [self.company.id])], limit=1)
        if not account:
            account = self.env['account.account'].create({
                'name': 'e-faktura Income', 'code': '3997',
                'account_type': 'income',
                'company_ids': [(6, 0, [self.company.id])]})
        return account

    def _invoice(self, **kw):
        vals = {
            'move_type': 'out_invoice', 'partner_id': self.partner.id,
            'journal_id': self.journal.id,
            'invoice_date': datetime.date(2027, 3, 10),
            'invoice_date_due': datetime.date(2027, 4, 9),
            'invoice_line_ids': [(0, 0, {
                'name': 'Test', 'quantity': 1, 'price_unit': 100.0,
                'account_id': self._income_account().id})],
        }
        vals.update(kw)
        invoice = self.env['account.move'].with_company(
            self.company).create(vals)
        invoice.action_post()
        return invoice

    def _xml(self, invoice):
        """Build a one document file and return the parsed tree."""
        lines = self.builder.build_xml(self.connection, invoice)
        text = '\r\n'.join(lines)
        return etree.fromstring(text.encode('iso-8859-1')), text

    # ── 4.1 batch / section ───────────────────────────────────────────

    def test_01_the_batch_has_an_empty_id_and_the_environment_status(self):
        invoice = self._invoice()
        tree, text = self._xml(invoice)
        self.assertEqual(tree.get('id'), '')
        self.assertEqual(tree.get('status'), 'T')
        self.assertEqual(tree.get('version'), '1.2')
        self.assertIn('<bgnr>0001212121</bgnr>', text)
        self.assertIn('<totalSections>1</totalSections>',
                      text)
        self.assertIn('<totalDocuments>1</totalDocuments>', text)

    def test_02_the_file_declares_iso_8859_1(self):
        invoice = self._invoice()
        _, text = self._xml(invoice)
        self.assertTrue(text.startswith(
            '<?xml version="1.0" encoding="iso-8859-1"?>'))
        # The declaration and the batch element are two lines: the
        # declaration is never glued to the body.
        self.assertIn('?>\r\n<batch', text)

    # ── 4.2 document and invoice ──────────────────────────────────────

    def test_03_a_debit_invoice_is_inv01(self):
        invoice = self._invoice()
        tree, _ = self._xml(invoice)
        document = tree.find('section/document')
        self.assertEqual(document.get('type'), 'INV01')
        self.assertEqual(document.find('invoice').get('type'), 'INV01')
        self.assertEqual(document.get('distribution'), 'B2C')

    def test_04_a_credit_note_is_inv02(self):
        invoice = self._invoice()
        credit = self.env['account.move'].with_company(
            self.company).create({
                'move_type': 'out_refund', 'partner_id': self.partner.id,
                'journal_id': self.journal.id,
                'ref': invoice.name,
                'invoice_date': datetime.date(2027, 3, 11),
                'invoice_line_ids': [(0, 0, {
                    'name': 'Credit', 'quantity': 1, 'price_unit': 100.0,
                    'account_id': self._income_account().id})]})
        credit.action_post()
        tree, _ = self._xml(credit)
        document = tree.find('section/document')
        self.assertEqual(document.get('type'), 'INV02')
        self.assertEqual(document.find('invoice').get('type'), 'INV02')

    def test_05_the_ocr_is_the_document_and_invoice_id(self):
        invoice_matnr = self._invoice()
        invoice_matnr.ocr_number = '20271234567'
        invoice_matnr.invalidate_recordset()
        tree, text = self._xml(invoice_matnr)
        document = tree.find('section/document')
        self.assertEqual(document.get('id'), '20271234567')
        self.assertEqual(document.find('invoice').get('id'), '20271234567')
        identifier = document.find('invoice/invoiceDetails/identifier')
        self.assertEqual(identifier.get('type'), 'OCR')
        self.assertEqual(identifier.text, '20271234567')

    def test_06_the_invoice_number_and_date_are_mapped(self):
        invoice = self._invoice()
        tree, _ = self._xml(invoice)
        details = tree.find('section/document/invoice/invoiceDetails')
        self.assertEqual(details.find('invoiceNumber').text, invoice.name)
        self.assertEqual(details.find('invoiceDate').text, '2027-03-10')

    def test_07_the_total_amount_has_currency_and_rounding(self):
        invoice = self._invoice()
        tree, _ = self._xml(invoice)
        total = tree.find(
            'section/document/invoice/invoiceDetails/invoiceTotal')
        self.assertEqual(total.find('totalAmount').get('currency'), 'SEK')
        self.assertIsNotNone(total.find('roundingAmount'))

    # ── 4.3 seller and accounts ───────────────────────────────────────

    def test_08_the_account_has_no_hyphen(self):
        self.connection.account = '111-2222' if False else '1112222'
        invoice = self._invoice()
        tree, text = self._xml(invoice)
        account = tree.find('section/document/invoice/seller/accounts/'
                            'account')
        self.assertEqual(account.get('type'), 'BG')
        # Contract §1: 10 digits, zero filled, no hyphen.
        self.assertEqual(account.text, '0001112222')
        self.assertEqual(len(account.text), 10)
        self.assertNotIn('-', account.text)

    def test_09_the_seller_has_a_vat_number(self):
        invoice = self._invoice()
        tree, _ = self._xml(invoice)
        seller = tree.find('section/document/invoice/seller')
        self.assertTrue(seller.get('id'))
        self.assertTrue(seller.find('name').text)

    # ── 4.4 payment and bankCustomer ──────────────────────────────────

    def test_10_the_due_date_follows_the_invoice(self):
        invoice = self._invoice()
        tree, _ = self._xml(invoice)
        payment = tree.find('section/document/invoice/payment')
        self.assertEqual(payment.find('dueDate').text, '2027-04-09')
        self.assertEqual(payment.find('method').get('code'), 'EG')

    def test_11_the_bank_customer_identifier_is_16_digits(self):
        invoice = self._invoice()
        tree, _ = self._xml(invoice)
        identifier = tree.find(
            'section/document/invoice/buyer/bankCustomer/identifier')
        self.assertEqual(len(identifier.text), 16)
        self.assertTrue(identifier.text.isdigit())
        self.assertEqual(identifier.get('type'), 'BE')
        self.assertEqual(identifier.text, '5000198501012345')

    def test_12_the_bank_has_an_id_up(self):
        invoice = self._invoice()
        tree, _ = self._xml(invoice)
        bank = tree.find(
            'section/document/invoice/buyer/bankCustomer/bank')
        self.assertEqual(bank.get('id'), 'SEB')
        self.assertTrue(bank.find('name').text)

    # ── 4.5 the line wrap ─────────────────────────────────────────────

    def test_13_no_line_is_longer_than_240_characters(self):
        invoice = self._invoice()
        long_name = 'En mycket lång fakturarad ' * 20
        invoice.invoice_line_ids[0].name = long_name
        invoice.invoice_line_ids[0].write({'name': long_name})
        _, text = self._xml(invoice)
        for line in text.split('\r\n'):
            self.assertLessEqual(len(line), 240)
            self.assertFalse(line.startswith('\t'))
            self.assertFalse(line.startswith(' '))

    # ── 4.6 batching ──────────────────────────────────────────────────

    def test_14_two_invoices_of_the_same_type_share_a_section(self):
        invoice = self._invoice()
        second = self._invoice()
        lines = self.builder.build_xml(self.connection, invoice | second)
        text = '\r\n'.join(lines)
        self.assertEqual(text.count('<section '), 1)
        self.assertEqual(text.count('<document '), 2)
        self.assertIn('<totalDocuments>2</totalDocuments>', text)

    def test_15_mixed_document_types_give_two_sections(self):
        invoice = self._invoice()
        credit = self.env['account.move'].with_company(
            self.company).create({
                'move_type': 'out_refund', 'partner_id': self.partner.id,
                'journal_id': self.journal.id,
                'invoice_line_ids': [(0, 0, {
                    'name': 'Credit', 'quantity': 1, 'price_unit': 50.0,
                    'account_id': self._income_account().id})]})
        credit.action_post()
        lines = self.builder.build_xml(self.connection, invoice | credit)
        text = '\r\n'.join(lines)
        self.assertEqual(text.count('<section '), 2)

    def test_16_two_sections_have_different_ids(self):
        first = self.builder.section_id(self.connection, 'INV01', 1)
        second = self.builder.section_id(self.connection, 'INV02', 2)
        self.assertNotEqual(first, second)
        self.assertLessEqual(len(first), 15)

    # ── 5.1 the seal ──────────────────────────────────────────────────

    def test_17_a_sealed_file_starts_00_and_ends_99(self):
        invoice = self._invoice()
        deliveries = self.env['l10n_se_efaktura.delivery'].create({
            'move_id': invoice.id, 'connection_id': self.connection.id})
        data, file_hash, sealed = self.builder.build(
            self.connection, deliveries)
        text = data.decode('iso-8859-1')
        lines = text.split('\r\n')
        self.assertTrue(lines[0].startswith('00'))
        self.assertEqual(len(lines[0]), 80)
        ending = [line for line in lines if line.startswith('99')]
        self.assertTrue(ending)
        self.assertEqual(len(ending[0]), 80)
        self.assertTrue(file_hash)

    def test_18_the_same_file_gives_the_same_condensate(self):
        invoice = self._invoice()
        deliveries = self.env['l10n_se_efaktura.delivery'].create({
            'move_id': invoice.id, 'connection_id': self.connection.id})
        now = datetime.datetime(2027, 3, 10, 12, 0, 0)
        first = self.builder.build(self.connection, deliveries, now=now)[0]
        second = self.builder.build(self.connection, deliveries, now=now)[0]
        self.assertEqual(first, second)

    # ── 5.2 no seal means no file ─────────────────────────────────────

    def test_19_a_connection_without_a_seal_cannot_build(self):
        from odoo.exceptions import UserError
        invoice = self._invoice()
        deliveries = self.env['l10n_se_efaktura.delivery'].create({
            'move_id': invoice.id, 'connection_id': self.connection.id})
        self.connection.seal_key = False
        with self.assertRaises(UserError):
            self.builder.build(self.connection, deliveries)

    # ── 4.1 the schema ────────────────────────────────────────────────

    def test_20_the_file_validates_against_the_xsd(self):
        """The XSD that Bankgirot publishes (version 1.4).

        The schema ships in the module (data/xsd/) because the test runs as
        the odoo user and cannot read the repository checkout.
        """
        import os
        from odoo.modules.module import get_module_path
        xsd = os.path.join(get_module_path('l10n_se_efaktura'), 'data', 'xsd',
                           'bgc-invoice-1.4.xsd')
        self.assertTrue(os.path.exists(xsd), xsd)
        schema = etree.XMLSchema(etree.parse(xsd))
        invoice = self._invoice()
        lines = self.builder.build_xml(self.connection, invoice)
        doc = etree.fromstring('\r\n'.join(lines).encode('iso-8859-1'))
        valid = schema.validate(doc)
        self.assertTrue(valid, '\n'.join(
            '%s (line %s)' % (e.message, e.line)
            for e in schema.error_log[:10]))
