# -*- coding: utf-8 -*-
# Copyright 2026 Vertel Sverige AB (https://vertel.se)
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl.html).
import base64
import csv
import io
import zipfile

from odoo.exceptions import ValidationError
from odoo.tests.common import TransactionCase


class TestMyntBooking(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        cls.journal = cls.env['account.journal'].create({
            'name': 'Mynt Test', 'code': 'MTST', 'type': 'card',
            'company_id': cls.company.id,
            'card_debit_account': cls.env['account.account'].search(
                [('company_ids', 'in', cls.company.id), ('code', '=', '2440')], limit=1).id,
            'card_credit_account': cls.env['account.account'].search(
                [('company_ids', 'in', cls.company.id), ('code', '=', '4000')], limit=1).id,
        })
        cls.booking = cls.env['l10n_se_mynt.booking']

    def _transaction(self, **over):
        txn = {
            'date': '2026-12-15', 'amount': -100.0, 'currency': 'SEK',
            'original_amount': 0.0, 'original_currency': 'SEK',
            'vat_amount': -20.0, 'vat_rate': '25', 'reverse_vat': '',
            'description': 'Kontorsmaterial', 'account_ref': '4000',
            'category': 'Purchase', 'comment': '', 'filename': '',
            'settlement_status': 'SETTLED', 'person': 'Anna',
            'team': 'Team A', 'card_number': '1234', 'card_name': 'Mynt Card',
            'accounting_status': '',
        }
        txn.update(over)
        return txn

    def test_expense_account_by_code(self):
        account = self.booking.mynt_expense_account(self.journal, '4000')
        self.assertEqual(account.code, '4000')

    def test_expense_account_falls_back_to_journal(self):
        account = self.booking.mynt_expense_account(self.journal, '')
        self.assertEqual(account, self.journal.card_credit_account)

    def test_tax_resolves_by_rate_on_the_swedish_chart(self):
        tax = self.booking.mynt_resolve_tax(25.0, self.company)
        self.assertTrue(tax, "25 % input VAT must resolve on the Swedish chart")
        self.assertEqual(tax.amount, 25.0)
        self.assertEqual(tax.type_tax_use, 'purchase')

    def test_tax_for_unknown_rate_raises(self):
        with self.assertRaises(ValidationError):
            self.booking.mynt_tax_ids(17.0, self.company)

    def test_move_type_is_invoice_for_purchase_and_refund_for_money_back(self):
        self.assertEqual(self.booking.mynt_move_type(-100.0), 'in_invoice')
        self.assertEqual(self.booking.mynt_move_type(100.0), 'in_refund')

    def test_net_amount_is_amount_minus_vat(self):
        self.assertEqual(self.booking.mynt_net_amount(-100.0, -20.0), -80.0)

    def test_move_values_give_net_expense_and_vat_on_separate_lines(self):
        move = self.booking.mynt_create_move(self.journal, self._transaction())
        self.assertEqual(move.move_type, 'in_invoice')
        self.assertFalse(move.checked)
        expense = move.invoice_line_ids
        self.assertEqual(len(expense), 1)
        self.assertEqual(expense.account_id.code, '4000')
        self.assertEqual(expense.tax_ids.amount, 25.0)
        taxes = move.line_ids.filtered(lambda l: l.display_type == 'tax')
        self.assertEqual(len(taxes), 1)
        self.assertAlmostEqual(expense.price_subtotal, 80.0, places=2)
        self.assertAlmostEqual(taxes.debit, 20.0, places=2)

    def test_move_without_vat_has_no_tax_line(self):
        move = self.booking.mynt_create_move(
            self.journal, self._transaction(vat_amount=0.0, vat_rate='0'))
        self.assertFalse(move.line_ids.filtered(lambda l: l.display_type == 'tax'))

    def test_statement_is_one_per_month_and_reused(self):
        first = self.booking.mynt_statement(self.journal, '2026-12-15')
        second = self.booking.mynt_statement(self.journal, '2026-12-20')
        self.assertEqual(first, second)
        other_month = self.booking.mynt_statement(self.journal, '2027-01-02')
        self.assertNotEqual(first, other_month)

    def test_top_up_links_as_repayment_not_purchase(self):
        statement = self.booking.mynt_statement(self.journal, '2026-12-17')
        txn = self._transaction(amount=500.0, vat_amount=0.0, vat_rate='0',
                                category='Top up')
        move = self.booking.mynt_create_move(self.journal, txn)
        line = self.booking.mynt_create_statement_line(txn, move, statement)
        self.assertEqual(line.repayment_account_card_statement_id, statement)
        self.assertFalse(line.account_card_statement_id)

    def test_purchase_line_hangs_on_the_statement(self):
        statement = self.booking.mynt_statement(self.journal, '2026-12-15')
        move = self.booking.mynt_create_move(self.journal, self._transaction())
        line = self.booking.mynt_create_statement_line(
            self._transaction(), move, statement)
        self.assertEqual(line.account_card_statement_id, statement)

    # ── The CSV import uses the same booking ──────────────────────────

    def _zip(self):
        header = [
            'Date', 'Amount', 'Currency', 'Original amount', 'Original currency',
            'VAT amount', 'VAT rate', 'Reverse VAT', 'Description', 'Account',
            'Category', 'Comment', 'Filename', 'Settlement status', 'Person',
            'Team', 'Card number', 'Card name', 'Accounting status']
        row = ['2026-12-15', '-100.00', 'SEK', '0', 'SEK', '-20.00', '25', '',
               'Kontorsmaterial', '4000', 'Purchase', '', 'kvitto1.pdf',
               'SETTLED', 'Anna', 'Team A', '1234', 'Mynt Card', '']
        out = io.StringIO()
        writer = csv.writer(out, lineterminator='\r\n')
        writer.writerow(header)
        writer.writerow(row)
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, 'w') as zf:
            zf.writestr('mynt.csv', out.getvalue().encode('utf-8'))
            zf.writestr('kvitto1.pdf', b'%PDF-1.4 fake')
        return buf.getvalue()

    def test_csv_import_books_the_same_as_the_helper(self):
        """The import wizard must give the same move as the shared helper."""
        Import = self.env['account.statement.import'].with_context(
            journal_id=self.journal.id)
        expected = self.booking.mynt_move_values(
            self.journal, self._transaction(comment=''))
        wizard = Import.create({
            'statement_file': base64.b64encode(self._zip()),
            'statement_filename': 'mynt-2026-12.zip',
        })
        wizard.import_single_file(base64.b64decode(wizard.statement_file), {
            'statement_ids': [], 'notifications': []})
        statement = self.env['account.card.statement'].search(
            [('journal_id', '=', self.journal.id)], order='id desc', limit=1)
        self.assertTrue(statement, "the CSV import must create a statement")
        line = statement.account_card_statement_line_ids[:1]
        self.assertTrue(line)
        move = line.account_move_id
        self.assertEqual(move.move_type, expected['move_type'])
        line_product = move.invoice_line_ids.filtered(
            lambda l: l.display_type == 'product')
        self.assertEqual(
            line_product.account_id.code,
            expected['invoice_line_ids'][0][2]['account_id']
            and self.env['account.account'].browse(
                expected['invoice_line_ids'][0][2]['account_id']).code)
        self.assertAlmostEqual(
            line_product.price_subtotal,
            expected['invoice_line_ids'][0][2]['price_unit'], places=2)
        self.assertEqual(move.attachment_ids.mapped('name'), ['kvitto1.pdf'])
