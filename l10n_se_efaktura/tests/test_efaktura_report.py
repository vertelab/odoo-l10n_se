# Copyright 2026 Vertel Sverige AB (https://vertel.se)
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl.html).
"""Tasks 7.1–7.5: reports, status mapping, the waiting window, printed."""

import datetime

from odoo.tests import TransactionCase, tagged

SEAL_KEY = '1234567890ABCDEF1234567890ABCDEF'

REPORT_FILE = 99
REPORT_SECTION = 98
REPORT_DOCUMENT = 97


def report(batch_code=None, section_code=None, document_code=None,
           section_id='166548', document_id='20271234567',
           printed=0, extra=''):
    """The report as BGC Invoice 1.3.10 kap. 9 writes it."""
    batch_status = ''
    if batch_code:
        batch_status = (
            '<batchStatus><statuses><status code="%s">File rejected'
            '</status></statuses>'
            '<totalSections>1</totalSections>'
            '<totalDocuments>1</totalDocuments>'
            '<totalDocumentsRejected>1</totalDocumentsRejected>'
            '<totalDocumentsPrinted>%s</totalDocumentsPrinted>'
            '</batchStatus>' % (batch_code, printed))
    section_status = ''
    if section_code or printed:
        # totalDocumentsPrinted sits at file or section level (kap. 9.1,
        # 9.2.1) — never on the document.
        code_xml = ''
        if section_code:
            code_xml = ('<statuses><status code="%s">Section rejected'
                        '</status></statuses>' % section_code)
        section_status = (
            '<sectionStatus>%s'
            '<totalDocuments>1</totalDocuments>'
            '<totalDocumentsPrinted>%s</totalDocumentsPrinted>'
            '</sectionStatus>' % (code_xml, printed))
    document = ''
    if document_code:
        document = (
            '<document id="%s"><documentDetails/>'
            '<invoice id="%s"/>'
            '<statuses><status code="%s">Document rejected'
            '</status></statuses></document>' % (
                document_id, document_id, document_code))
    return (
        '<?xml version="1.0" encoding="iso-8859-1"?>'
        '<batch id="1234" status="P" version="1.2">'
        '<batchDetails><bgnr>0001212121</bgnr>'
        '<totalSections>1</totalSections></batchDetails>%s'
        '<section id="%s" bgnr="0001212121" bgnrType="originator">'
        '<sectionDetails><totalDocuments>1</totalDocuments></sectionDetails>'
        '%s%s</section></batch>' % (
            batch_status, section_id, section_status, document) + extra)


@tagged('post_install', '-at_install')
class TestEfakturaReport(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env = cls.env(context=dict(cls.env.context, tracking_disable=True))
        cls.company = cls.env.company
        cls.connection = cls.env['l10n_se_efaktura.connection'].create({
            'company_id': cls.company.id, 'environment': 'test',
            'agreement_bgnr': '0001212121', 'seal_key': SEAL_KEY})
        cls.partner = cls.env['res.partner'].create({
            'name': 'Rapport Kund', 'is_company': False})
        cls.journal = cls.env['account.journal'].search([
            ('type', '=', 'sale'), ('company_id', '=', cls.company.id)],
            limit=1)
        cls.reports = cls.env['l10n_se_efaktura.report']

    def _income_account(self):
        account = self.env['account.account'].search([
            ('account_type', '=', 'income'),
            ('company_ids', 'in', [self.company.id])], limit=1)
        return account or self.env['account.account'].create({
            'name': 'e-faktura Income', 'code': '3996',
            'account_type': 'income',
            'company_ids': [(6, 0, [self.company.id])]})

    def _invoice(self, name=None):
        invoice = self.env['account.move'].with_company(
            self.company).create({
                'move_type': 'out_invoice', 'partner_id': self.partner.id,
                'journal_id': self.journal.id,
                'invoice_line_ids': [(0, 0, {
                    'name': 'Rad', 'quantity': 1, 'price_unit': 100.0,
                    'account_id': self._income_account().id})]})
        invoice.action_post()
        return invoice

    def _delivery(self, invoice, section_id='166548',
                  document_id='20271234567', status='sent'):
        return self.env['l10n_se_efaktura.delivery'].create({
            'move_id': invoice.id, 'connection_id': self.connection.id,
            'section_id': section_id, 'document_id': document_id,
            'status': status, 'sent_at': datetime.datetime.now()})

    def _report(self, content, file_name='report-1.xml'):
        record = self.reports.create({
            'name': file_name, 'connection_id': self.connection.id,
            'file_name': file_name, 'content': content})
        record.action_parse()
        return record

    # ── 7.1 the three levels ──────────────────────────────────────────

    def test_01_a_vb_code_is_the_file_level(self):
        record = self._report(report(batch_code='VB23'))
        status = record.status_ids[:1]
        self.assertEqual(status.level, 'batch')
        self.assertEqual(status.code, 'VB23')

    def test_02_a_vs_code_is_the_section_level(self):
        record = self._report(report(section_code='VS12'))
        self.assertEqual(record.status_ids[:1].level, 'section')

    def test_03_a_vd_code_is_the_document_level(self):
        record = self._report(report(document_code='VD67'))
        self.assertEqual(record.status_ids[:1].level, 'document')

    def test_04_the_counts_are_read(self):
        record = self._report(report(document_code='VD67', printed=1))
        self.assertEqual(record.printed_count, 1)

    # ── 7.2 the mapping ───────────────────────────────────────────────

    def test_05_a_vd_code_rejects_that_invoice(self):
        invoice = self._invoice()
        delivery = self._delivery(invoice)
        self._report(report(document_code='VD67',
                            document_id=delivery.document_id))
        self.assertEqual(delivery.status, 'rejected')
        self.assertEqual(delivery.error_code, 'VD67')
        self.assertEqual(delivery.error_level, 'document')
        self.assertTrue(delivery.rejected_at)

    def test_06_a_vs_code_rejects_the_section(self):
        invoice = self._invoice()
        delivery = self._delivery(invoice)
        self._report(report(section_code='VS12',
                            section_id=delivery.section_id))
        self.assertEqual(delivery.status, 'rejected')
        self.assertEqual(delivery.error_code, 'VS12')
        self.assertEqual(delivery.error_level, 'section')

    def test_07_a_vb_code_rejects_everything_in_the_file(self):
        invoice = self._invoice()
        delivery = self._delivery(invoice)
        self._report(report(batch_code='VB23'))
        self.assertEqual(delivery.status, 'rejected')
        self.assertEqual(delivery.error_code, 'VB23')
        self.assertEqual(delivery.error_level, 'batch')

    def test_08_the_message_is_posted_on_the_invoice(self):
        invoice = self._invoice()
        delivery = self._delivery(invoice)
        self._report(report(document_code='VD67',
                            document_id=delivery.document_id))
        body = ' '.join(invoice.message_ids.mapped('body') or [])
        self.assertIn('VD67', body)

    # ── 7.3 the waiting window ────────────────────────────────────────

    def test_09_a_sent_invoice_is_not_delivered_before_the_window(self):
        invoice = self._invoice()
        delivery = self._delivery(invoice)
        delivery.sent_at = datetime.datetime.now()
        self.reports._close_waiting_window(self.connection)
        self.assertEqual(delivery.status, 'sent')

    def test_10_a_sent_invoice_is_delivered_after_the_window(self):
        invoice = self._invoice()
        delivery = self._delivery(invoice)
        delivery.sent_at = datetime.datetime.now() - datetime.timedelta(
            days=5)
        self.reports._close_waiting_window(self.connection)
        self.assertEqual(delivery.status, 'delivered')
        self.assertTrue(delivery.delivered_at)

    # ── 7.4 printed ───────────────────────────────────────────────────

    def test_11_a_printed_invoice_is_printed_not_delivered(self):
        invoice = self._invoice()
        delivery = self._delivery(invoice)
        self._report(report(document_code='VD67', printed=1,
                            document_id=delivery.document_id))
        self.assertEqual(delivery.status, 'printed')
        self.assertNotEqual(delivery.status, 'delivered')
        self.assertTrue(delivery.printed_at)

    # ── 7.5 idempotent ────────────────────────────────────────────────

    def test_12_the_same_file_twice_changes_nothing(self):
        invoice = self._invoice()
        delivery = self._delivery(invoice)
        record = self._report(report(document_code='VD67',
                                     document_id=delivery.document_id))
        rejected_at = delivery.rejected_at
        record.action_parse()
        self.assertEqual(delivery.rejected_at, rejected_at)
        self.assertEqual(delivery.status, 'rejected')

    def test_13_the_same_report_cannot_be_stored_twice(self):
        from odoo.tools import mute_logger
        self._report(report(document_code='VD67'))
        with mute_logger('odoo.sql_db'), self.cr.savepoint():
            with self.assertRaises(Exception):
                self.reports.create({
                    'name': 'again', 'connection_id': self.connection.id,
                    'file_name': 'report-1.xml', 'content': ''})
