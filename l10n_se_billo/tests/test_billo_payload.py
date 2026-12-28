# Copyright 2026 Vertel Sverige AB (https://vertel.se)
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl.html).
"""Tasks 4.1–4.5: the payload builder and the retain rules."""

from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged


@tagged('post_install', '-at_install')
class TestBilloPayload(TransactionCase):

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
        cls.Payload = cls.env['l10n_se_billo.payload']
        cls.pdf = b'%PDF-1.4 test'

    def _files(self):
        return [self.Payload.pdf_part('invoice.pdf', self.pdf)]

    # ── 4.1 the invoice payload ───────────────────────────────────────

    def test_01_invoice_payload_has_payment_with_se_ocr(self):
        payment = self.Payload.payment_details(
            self.connection, amount=125.50, due_date='2026-01-31',
            reference='2026000019')
        payload = self.Payload.build(
            self.connection, 'invoice', {'ssn': '191212121212'},
            'Invoice 1', self._files(), payment=payment,
            invoice_reference='Invoice Nr #1')
        self.assertEqual(payload['ssn'], '191212121212')
        self.assertNotIn('vat', payload)
        self.assertEqual(payload['type'], 'invoice')
        self.assertEqual(payload['subject'], 'Invoice 1')
        self.assertEqual(payload['context']['invoice']['payment']['type'],
                         'SE_OCR')
        self.assertEqual(
            payload['context']['invoice']['payment']['reference'],
            '2026000019')
        self.assertEqual(
            payload['context']['invoice']['payment']['total_owed'], '125.50')
        self.assertEqual(
            payload['context']['invoice']['payment']['currency'], 'SEK')
        self.assertEqual(
            payload['context']['invoice']['invoice_reference'],
            'Invoice Nr #1')

    def test_02_files_are_base64(self):
        payload = self.Payload.build(
            self.connection, 'invoice', {'ssn': '191212121212'}, 'Invoice 1',
            self._files(),
            payment={'payable': True, 'currency': 'SEK'})
        self.assertTrue(payload['files'][0]['data'])
        self.assertEqual(payload['files'][0]['content_type'],
                         'application/pdf')

    # ── 4.2 responsive_part and HTML validation ───────────────────────

    def test_03_responsive_html_with_script_is_refused(self):
        with self.assertRaises(UserError):
            self.Payload.html_part(
                'invoice.html', '<html><script>alert(1)</script></html>')

    def test_04_responsive_html_with_external_resource_is_refused(self):
        with self.assertRaises(UserError):
            self.Payload.html_part(
                'invoice.html',
                '<html><img src="https://evil.example/x.png"></html>')

    def test_05_a_clean_responsive_html_is_accepted(self):
        part = self.Payload.html_part(
            'invoice.html', '<html><body><p>Hello</p></body></html>')
        self.assertEqual(part['content_type'], 'text/html')
        self.assertTrue(part['data'])

    def test_06_the_responsive_part_goes_into_the_file(self):
        responsive = self.Payload.html_part(
            'invoice.html', '<html><body><p>Hello</p></body></html>')
        part = self.Payload.pdf_part(
            'invoice.pdf', self.pdf, responsive=responsive)
        self.assertIn('responsive_part', part)
        self.assertEqual(part['responsive_part']['content_type'],
                         'text/html')

    # ── 4.4 stable payload ────────────────────────────────────────────

    def test_07_the_builder_is_deterministic(self):
        import json
        first = json.dumps(self.Payload.build(
            self.connection, 'invoice', {'ssn': '191212121212'}, 'Invoice 1',
            self._files(), payment={'payable': True, 'currency': 'SEK'},
            generated_at='2026-01-01T10:00:00Z'))
        second = json.dumps(self.Payload.build(
            self.connection, 'invoice', {'ssn': '191212121212'}, 'Invoice 1',
            self._files(), payment={'payable': True, 'currency': 'SEK'},
            generated_at='2026-01-01T10:00:00Z'))
        self.assertEqual(first, second)
        self.assertIn('generated_at', first)

    # ── 4.5 retain rules ──────────────────────────────────────────────

    def test_08_retain_is_forbidden_for_an_invoice(self):
        payment = self.Payload.payment_details(
            self.connection, amount=100.0, due_date='2026-01-31',
            reference='1')
        with self.assertRaises(UserError):
            self.Payload.build(
                self.connection, 'invoice', {'ssn': '191212121212'},
                'Invoice 1', self._files(), payment=payment, retain=True)

    def test_09_retain_is_allowed_for_letter_salary(self):
        payload = self.Payload.build(
            self.connection, 'letter.salary', {'ssn': '191212121212'},
            'Salary', self._files(), retain=True, retention_days=390)
        self.assertTrue(payload['retain'])
        self.assertEqual(payload['retention_days'], 390)
        self.assertNotIn('context', payload)

    def test_10_retain_is_not_allowed_for_plain_letter(self):
        with self.assertRaises(UserError):
            self.Payload.build(
                self.connection, 'letter', {'ssn': '191212121212'},
                'Letter', self._files(), retain=True)

    def test_11_an_unknown_type_is_refused_before_any_call(self):
        with self.assertRaises(UserError):
            self.Payload.build(
                self.connection, 'invoice.bogus', {'ssn': '191212121212'},
                'Bogus', self._files())

    def test_12_exactly_one_identifier_is_required(self):
        with self.assertRaises(UserError):
            self.Payload.build(
                self.connection, 'letter',
                {'ssn': '191212121212', 'vat': 'SE559138671801'}, 'Letter',
                self._files())
        with self.assertRaises(UserError):
            self.Payload.build(
                self.connection, 'letter', {}, 'Letter', self._files())

    def test_13_a_letter_cannot_carry_payment_details(self):
        with self.assertRaises(UserError):
            self.Payload.build(
                self.connection, 'letter', {'ssn': '191212121212'},
                'Letter', self._files(),
                payment={'payable': True, 'currency': 'SEK'})
