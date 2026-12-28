# Copyright 2026 Vertel Sverige AB (https://vertel.se)
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl.html).
"""Task 3: the notification files (anmälan / avanmälan)."""

import re

from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged

POST_LENGTH = 80


def post(post_type, customer_no, personnummer='', bank_id='', bank_code='',
         reference=''):
    return ('%s%s%s%s%s%s' % (
        post_type,
        customer_no.rjust(10, '0')[:10],
        personnummer.ljust(12)[:12],
        bank_id.ljust(4)[:4],
        bank_code.ljust(4)[:4],
        reference.ljust(22)[:22],
    )).ljust(POST_LENGTH)


def notification_file(rows, customer_no='123456', notified=0, removed=0):
    lines = [post('01', customer_no)]
    for row in rows:
        lines.append(row)
    lines.append(post('99', customer_no, reference=''))
    return '\r\n'.join(lines) + '\r\n'


@tagged('post_install', '-at_install')
class TestEfakturaNotification(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env = cls.env(context=dict(cls.env.context, tracking_disable=True))
        cls.company = cls.env.company
        cls.file = cls.env['l10n_se_efaktura.notification.file']

    # ── 3.1 parse ─────────────────────────────────────────────────────

    def test_01_a_notification_post_gives_yes(self):
        content = notification_file([
            post('25', '123456', '198501012345', 'SEB', '5000')])
        record = self.file.create({
            'name': 'BFEP.IAGAG.K0123456', 'company_id': self.company.id,
            'content': content})
        record.action_parse()
        self.assertEqual(record.state, 'parsed')
        self.assertEqual(record.notified_count, 1)
        self.assertEqual(record.removed_count, 0)
        row = self.env['l10n_se_efaktura.notification'].search([
            ('company_id', '=', self.company.id),
            ('personnummer', '=', '198501012345')], limit=1)
        self.assertTrue(row)
        self.assertEqual(row.state, 'notified')

    def test_02_a_removal_post_gives_no(self):
        content = notification_file([
            post('26', '123456', '198501012345', 'SEB', '5000', 'B123')])
        record = self.file.create({
            'name': 'BFEP.IAGAG.K0123456', 'company_id': self.company.id,
            'content': content})
        record.action_parse()
        self.assertEqual(record.removed_count, 1)
        row = self.env['l10n_se_efaktura.notification'].search([
            ('personnummer', '=', '198501012345')], limit=1)
        self.assertEqual(row.state, 'removed')

    def test_03_every_post_is_80_characters(self):
        content = notification_file([
            post('25', '123456', '198501012345', 'SEB', '5000')])
        for line in content.splitlines():
            self.assertEqual(len(line), POST_LENGTH)

    def test_04_a_wrong_post_length_is_refused(self):
        record = self.file.create({
            'name': 'BFEP.IAGAG.K0123456', 'company_id': self.company.id,
            'content': '01' + '0' * 20})
        record.action_parse()
        self.assertEqual(record.state, 'error')
        self.assertIn('80', record.error or '')

    def test_05_a_post_without_a_person_number_is_refused(self):
        bad = '25' + '0000123456' + 'xxxxxxxxxxxx' + ' ' * 52
        record = self.file.create({
            'name': 'bad', 'company_id': self.company.id,
            'content': bad})
        record.action_parse()
        self.assertEqual(record.state, 'error')

    def test_06_the_import_gives_the_partner_yes(self):
        partner = self.env['res.partner'].create({
            'name': 'Registrerad', 'is_company': False,
            'efaktura_personnummer': '198501012345',
            'efaktura_bank_id': 'SEB'})
        content = notification_file([
            post('25', '123456', '198501012345', 'SEB', '5000')])
        record = self.file.create({
            'name': 'BFEP.IAGAG.K0123456', 'company_id': self.company.id,
            'content': content})
        record.action_parse()
        partner._efaktura_registry_lookup()
        self.assertEqual(partner.efaktura_registry_status, 'ja')
        self.assertEqual(partner.efaktura_registry_source, 'own')

    # ── 3.2 export ────────────────────────────────────────────────────

    def test_07_the_export_has_80_character_posts(self):
        content = self.file.export_file(
            self.company,
            [('198501012345', 'SEB', '5000', 'notified', '')],
            customer_no='123456')
        for line in content.splitlines():
            self.assertEqual(len(line), POST_LENGTH,
                             '%r is %s' % (line, len(line)))

    def test_08_the_file_name_follows_the_pattern(self):
        name = self.file.file_name('123456')
        self.assertEqual(name, 'BFEP.IAGAG.K0123456')
        self.assertTrue(re.match(r'^BFEP\.IAGAG\.K0\d+$', name))

    def test_09_the_export_round_trips_through_the_parser(self):
        content = self.file.export_file(
            self.company,
            [('198501012345', 'SEB', '5000', 'notified', '')],
            customer_no='123456')
        record = self.file.create({
            'name': self.file.file_name('123456'),
            'company_id': self.company.id, 'content': content,
            'direction': 'out'})
        record.action_parse()
        self.assertEqual(record.state, 'parsed')
        self.assertEqual(record.notified_count, 1)

    def test_10_the_export_has_an_opening_and_a_total_post(self):
        content = self.file.export_file(
            self.company,
            [('198501012345', 'SEB', '5000', 'removed', 'B1')],
            customer_no='123456')
        lines = [line for line in content.splitlines() if line]
        self.assertEqual(lines[0][:2], '01')
        self.assertEqual(lines[-1][:2], '99')
        self.assertEqual(len(lines), 3)
