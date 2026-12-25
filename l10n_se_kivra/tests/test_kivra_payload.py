# Copyright 2026 Vertel Sverige AB (https://vertel.se)
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl.html).

from odoo.exceptions import UserError
from odoo.tests import tagged, TransactionCase


@tagged('post_install', '-at_install')
class TestKivraPayload(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env = cls.env(context=dict(cls.env.context, tracking_disable=True))
        cls.company = cls.env.ref('base.main_company')
        cls.connection = cls.env['l10n_se_kivra.connection'].create({
            'company_id': cls.company.id, 'environment': 'sandbox',
            'client_id': 'cid', 'client_secret': 'secret',
            'tenant_key': 'abcdef0123456789abcdef0123456789',
            'payment_method': 'bankgiro', 'account': '123-4567',
            'swish_alias': '1231231234'})
        cls.payload_builder = cls.env['l10n_se_kivra.payload']
        cls.parts = [cls.payload_builder.pdf_part('invoice.pdf', b'%PDF-1.4')]

    def _payment(self, **kw):
        vals = {'amount': 123.5, 'due_date': '2027-01-01',
                'reference': '426523791'}
        vals.update(kw)
        return self.payload_builder.payment_details(self.connection, **vals)

    # ── 6.3 the type controls the payload ──────────────────────────────

    def test_01_invoice_needs_payment_details(self):
        payload = self.payload_builder.build(
            self.connection, 'invoice', {'email': 'a@b.se'}, 'Invoice 1',
            self.parts, payment=self._payment())
        self.assertEqual(payload['type'], 'invoice')
        self.assertIn('payment_multiple_options', payload)
        self.assertNotIn('retain', payload)

    def test_02_invoice_never_gets_retain(self):
        with self.assertRaises(UserError):
            self.payload_builder.build(
                self.connection, 'invoice', {'email': 'a@b.se'}, 'Invoice 1',
                self.parts, payment=self._payment(), retain=True)

    def test_03_invoice_without_payment_is_refused(self):
        with self.assertRaises(UserError):
            self.payload_builder.build(
                self.connection, 'invoice', {'email': 'a@b.se'}, 'Invoice 1',
                self.parts)

    def test_04_retainable_letter_takes_retain_and_no_payment(self):
        payload = self.payload_builder.build(
            self.connection, 'letter.creditnotice', {'email': 'a@b.se'},
            'A credit notice', self.parts, retain=True, retention_time='30')
        self.assertTrue(payload['retain'])
        self.assertEqual(payload['retention_time'], '30')
        self.assertNotIn('payment_multiple_options', payload)

    def test_05_salaryslip_is_retainable(self):
        payload = self.payload_builder.build(
            self.connection, 'salaryslip', {'email': 'a@b.se'}, 'Salary',
            self.parts, retain=True)
        self.assertTrue(payload['retain'])
        self.assertNotIn('payment_multiple_options', payload)

    def test_06_letter_cannot_carry_payment(self):
        with self.assertRaises(UserError):
            self.payload_builder.build(
                self.connection, 'letter', {'email': 'a@b.se'}, 'A letter',
                self.parts, payment=self._payment())

    def test_07_unknown_type_is_refused_before_any_call(self):
        with self.assertRaises(UserError):
            self.payload_builder.build(
                self.connection, 'not.a.type', {'email': 'a@b.se'}, 'X',
                self.parts)

    def test_08_reminder_is_payable(self):
        payload = self.payload_builder.build(
            self.connection, 'invoice.reminder', {'email': 'a@b.se'},
            'Reminder', self.parts, payment=self._payment())
        self.assertIn('payment_multiple_options', payload)

    # ── the payload details ────────────────────────────────────────────

    def test_09_payment_details_follow_the_contract(self):
        payment = self._payment()
        self.assertTrue(payment['payable'])
        self.assertEqual(payment['currency'], 'SEK')
        self.assertEqual(payment['method'], 'bankgiro')
        self.assertEqual(payment['account'], '123-4567')
        option = payment['options'][0]
        self.assertEqual(option['type'], 'SE_OCR')
        self.assertEqual(option['reference'], '426523791')
        self.assertEqual(option['amount'], '123.50')
        self.assertEqual(option['due_date'], '2027-01-01')

    def test_10_swish_can_be_disabled(self):
        payment = self._payment(swish_enabled=False)
        self.assertEqual(payment['swish_alias'], 'disable')

    def test_11_payable_needs_a_positive_amount(self):
        with self.assertRaises(UserError):
            self._payment(amount=0)

    def test_12_reference_is_max_25_characters(self):
        payment = self._payment(reference='1' * 40)
        self.assertEqual(len(payment['options'][0]['reference']), 25)

    def test_13_exactly_one_identifier(self):
        with self.assertRaises(UserError):
            self.payload_builder.build(
                self.connection, 'letter', {'email': 'a@b.se',
                                            'ssn': '198001011234'},
                'X', self.parts)
        with self.assertRaises(UserError):
            self.payload_builder.build(
                self.connection, 'letter', {}, 'X', self.parts)

    def test_14_subject_is_cut_to_35_characters(self):
        payload = self.payload_builder.build(
            self.connection, 'letter', {'email': 'a@b.se'}, 'S' * 50,
            self.parts)
        self.assertEqual(len(payload['subject']), 35)
