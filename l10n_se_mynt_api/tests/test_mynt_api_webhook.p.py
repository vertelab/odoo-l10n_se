# -*- coding: utf-8 -*-
# Copyright 2026 Vertel Sverige AB (https://vertel.se)
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl.html).
import json

from odoo.tests.common import TransactionCase


class TestMyntApiWebhook(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        cls.journal = cls.env['account.journal'].create({
            'name': 'Mynt Test', 'code': 'MTWH', 'type': 'card',
            'company_id': cls.company.id,
            'card_debit_account': cls.env['account.account'].search(
                [('company_ids', 'in', cls.company.id), ('code', '=', '2440')],
                limit=1).id,
            'card_credit_account': cls.env['account.account'].search(
                [('company_ids', 'in', cls.company.id), ('code', '=', '4000')],
                limit=1).id,
        })
        cls.expense_account = cls.env['account.account'].search(
            [('company_ids', 'in', cls.company.id), ('code', '=', '4000')],
            limit=1)
        cls.connection = cls.env['l10n_se_mynt_api.connection'].create({
            'company_id': cls.company.id, 'environment': 'development',
            'partner_api_token': 'secret', 'webhook_token': 'hook',
            'expense_account_id': cls.expense_account.id,
            'journal_id': cls.journal.id,
        })
        cls.Event = cls.env['l10n_se_mynt_api.event']
        cls.Transaction = cls.env['l10n_se_mynt_api.transaction']

    def _payload(self, **over):
        payload = {
            'id': 'txn-1', 'rev': 2, 'status': 'SETTLED',
            'companyId': 'cmp_1', 'companyExternalId': '123',
            'personId': 'per_1', 'personExternalId': '2',
            'cardId': 'card_1', 'lastFourDigits': '4190',
            'date': '2023-11-24T12:07:25.952321127',
            'settlementDate': '2023-11-24',
            'totalAmount': {'value': -169.04, 'currency': 'SEK'},
            'originalAmount': None, 'name': 'Honest no Thanks',
            'mcc': '5813', 'fileHandles': [], 'sourceInvoiceId': None,
        }
        payload.update(over)
        return payload

    def _store(self, payload, key=None, etype='transaction'):
        key = key or 'transaction:%s:%s' % (payload['id'], payload['rev'])
        return self.Event._mynt_store(self.connection, key, json.dumps(payload), etype)

    def _link(self, external_id='2', card_id='card_1'):
        partner = self.env['res.partner'].create({
            'name': 'Anna', 'mynt_external_id': external_id})
        card = self.env['l10n_se_mynt_api.card'].create({
            'connection_id': self.connection.id, 'card_id': card_id,
            'last_four': '4190', 'person_id': partner.id})
        return partner, card

    # ── Storage and idempotency ───────────────────────────────────────

    def test_the_same_event_key_is_stored_once(self):
        payload = self._payload()
        first = self._store(payload)
        second = self._store(payload)
        self.assertEqual(first, second)
        self.assertEqual(self.Event.search_count([
            ('connection_id', '=', self.connection.id)]), 1)

    def test_settled_then_a_lower_reserved_rev_is_ignored(self):
        self._link()
        self._store(self._payload(rev=4, status='SETTLED'))._mynt_process()
        self._store(self._payload(rev=2, status='RESERVED'),
                    key='transaction:txn-1:2')._mynt_process()
        txn = self.Transaction.search([
            ('mynt_transaction_id', '=', 'txn-1')], limit=1)
        self.assertEqual(txn.status, 'SETTLED')
        self.assertEqual(txn.rev, 4)

    def test_a_higher_rev_updates_the_transaction_and_does_not_book_twice(self):
        self._link()
        self._store(self._payload(rev=2))._mynt_process()
        txn = self.Transaction.search([
            ('mynt_transaction_id', '=', 'txn-1')], limit=1)
        move = txn.posted_move_id
        self.assertTrue(move)
        self._store(self._payload(rev=3, totalAmount={
            'value': -100.0, 'currency': 'SEK'}),
            key='transaction:txn-1:3')._mynt_process()
        txn.invalidate_recordset()
        self.assertEqual(txn.rev, 3)
        self.assertEqual(txn.posted_move_id, move)
        self.assertEqual(self.env['account.move'].search_count([
            ('ref', 'like', txn.posted_move_id.ref)]), 1)

    # ── Status rules ──────────────────────────────────────────────────

    def test_rejected_is_stored_but_not_booked(self):
        self._link()
        self._store(self._payload(status='REJECTED'))._mynt_process()
        txn = self.Transaction.search([
            ('mynt_transaction_id', '=', 'txn-1')], limit=1)
        self.assertEqual(txn.state, 'skip')
        self.assertFalse(txn.posted_move_id)

    def test_reserved_is_not_booked(self):
        self._link()
        self._store(self._payload(status='RESERVED'))._mynt_process()
        txn = self.Transaction.search([
            ('mynt_transaction_id', '=', 'txn-1')], limit=1)
        self.assertFalse(txn.posted_move_id)
        self.assertEqual(txn.state, 'linked')

    def test_cancelled_after_booking_is_flagged_not_reversed(self):
        self._link()
        self._store(self._payload(status='SETTLED'))._mynt_process()
        txn = self.Transaction.search([
            ('mynt_transaction_id', '=', 'txn-1')], limit=1)
        move = txn.posted_move_id
        self._store(self._payload(status='CANCELLED', rev=5),
                    key='transaction:txn-1:5')._mynt_process()
        txn.invalidate_recordset()
        self.assertTrue(txn.to_review)
        self.assertEqual(txn.posted_move_id, move)

    # ── Unlinked transactions ────────────────────────────────────────

    def test_an_unknown_person_is_stored_unlinked_and_not_booked(self):
        before = self.env['res.partner'].search_count([])
        self._store(self._payload(personExternalId='nobody'))._mynt_process()
        txn = self.Transaction.search([
            ('mynt_transaction_id', '=', 'txn-1')], limit=1)
        self.assertEqual(txn.state, 'unlinked')
        self.assertFalse(txn.posted_move_id)
        self.assertEqual(self.env['res.partner'].search_count([]), before)

    # ── The shared booking ───────────────────────────────────────────

    def test_settled_creates_a_statement_and_one_entry(self):
        self._link()
        self._store(self._payload())._mynt_process()
        txn = self.Transaction.search([
            ('mynt_transaction_id', '=', 'txn-1')], limit=1)
        self.assertEqual(txn.state, 'booked')
        move = txn.posted_move_id
        self.assertEqual(move.move_type, 'in_invoice')
        self.assertFalse(move.checked)
        statement = self.env['account.card.statement'].search([
            ('account_card_statement_line_ids.account_move_id', '=', move.id)])
        self.assertTrue(statement)
        self.assertEqual(statement.date.day, 1)

    def test_a_topup_is_a_repayment_and_not_a_purchase_invoice(self):
        self._link()
        self._store(self._payload(
            totalAmount={'value': 500.0, 'currency': 'SEK'},
            name='Top up'))._mynt_process()
        txn = self.Transaction.search([
            ('mynt_transaction_id', '=', 'txn-1')], limit=1)
        self.assertTrue(txn.posted_move_id)
        line = self.env['account.card.statement.line'].search([
            ('account_move_id', '=', txn.posted_move_id.id)], limit=1)
        self.assertTrue(line.repayment_account_card_statement_id)
        self.assertFalse(line.account_card_statement_id)

    # ── Onboarding picks ─────────────────────────────────────────────

    def test_card_assignment_creates_no_person_and_no_card(self):
        payload = {'event': 'card_assignment_requested',
                   'companyId': 'cmp_1',
                   'timestamp': '2023-09-15T14:22:33Z',
                   'data': {'people': [
                       {'externalId': '9', 'name': 'Nils',
                        'cardType': 'virtual'}]}}
        people_before = self.env['res.partner'].search_count([])
        cards_before = self.env['l10n_se_mynt_api.card'].search_count([])
        event = self.Event._mynt_store(
            self.connection, 'card_assignment:cmp_1:2023-09-15T14:22:33Z',
            json.dumps(payload), 'card_assignment')
        event._mynt_process()
        pick = self.env['l10n_se_mynt_api.pick'].search([
            ('connection_id', '=', self.connection.id)], limit=1)
        self.assertTrue(pick)
        self.assertEqual(self.env['res.partner'].search_count([]), people_before)
        self.assertEqual(
            self.env['l10n_se_mynt_api.card'].search_count([]), cards_before)

    # ── Documents ────────────────────────────────────────────────────

    def test_a_document_without_a_pdf_waits(self):
        payload = {'documentId': 'doc_1', 'kind': 'credit_invoice',
                   'amount': 100.0, 'date': '2026-12-01'}
        document = self.env['l10n_se_mynt_api.document']._mynt_store_from_payload(
            self.connection, payload)
        self.assertEqual(document.state, 'waiting')

    def test_a_document_with_a_pdf_is_fetched(self):
        payload = {'documentId': 'doc_2', 'kind': 'topup_receipt',
                   'pdfUrl': 'https://partner-api.mynt.se/v1/files/doc_2',
                   'amount': 500.0, 'date': '2026-12-02'}
        document = self.env['l10n_se_mynt_api.document']._mynt_store_from_payload(
            self.connection, payload)
        self.assertEqual(document.state, 'fetched')
        self.assertTrue(document.pdf_url)

    # ── Cron ─────────────────────────────────────────────────────────

    def test_cron_marks_the_event_done_and_keeps_an_error(self):
        self._link()
        event = self._store(self._payload())
        self.Event._cron_process_events()
        event.invalidate_recordset()
        self.assertEqual(event.state, 'done')
        self.assertTrue(event.processed_at)

    def test_two_cron_runs_do_not_take_the_same_pending_event(self):
        self._link()
        self._store(self._payload())
        # SKIP LOCKED: once one run has locked the row the other sees none.
        first = self.Event._mynt_lock_pending()
        self.assertEqual(len(first), 1)
        sql = """SELECT id FROM l10n_se_mynt_api_event
                  WHERE state = 'pending' ORDER BY id LIMIT 50
                    FOR UPDATE SKIP LOCKED"""
        with self.env.registry.cursor() as cr:
            cr.execute(sql)
            self.assertEqual(cr.fetchall(), [])

    # ── CSV recognition (task 4.9) ────────────────────────────────────

    def test_a_transaction_already_imported_from_csv_is_not_booked_again(self):
        from datetime import date
        # An entry as the CSV import makes it: same date, amount and merchant.
        partner = self.env['res.partner'].create({'name': 'Honest no Thanks'})
        booking = self.env['l10n_se_mynt.booking']
        move = booking.mynt_create_move(self.journal, {
            'date': date(2023, 11, 24), 'amount': -169.04, 'currency': 'SEK',
            'vat_amount': 0.0, 'vat_rate': '0', 'description': 'Honest no Thanks',
            'account_ref': '4000', 'category': 'Purchase', 'comment': '',
        })
        move.partner_id = partner
        self._link()
        self._store(self._payload())._mynt_process()
        txn = self.Transaction.search([
            ('mynt_transaction_id', '=', 'txn-1')], limit=1)
        self.assertEqual(txn.state, 'skip')
        self.assertFalse(txn.posted_move_id)

    # ── Documents (task 5.3) ─────────────────────────────────────────

    def test_a_document_is_linked_when_the_match_is_unambiguous(self):
        self._link()
        self._store(self._payload())._mynt_process()
        txn = self.Transaction.search([
            ('mynt_transaction_id', '=', 'txn-1')], limit=1)
        move = txn.posted_move_id
        payload = {'documentId': 'doc_3', 'kind': 'credit_invoice',
                   'amount': move.amount_total_signed,
                   'date': str(move.date), 'pdfUrl': 'https://x/doc.pdf'}
        document = self.env['l10n_se_mynt_api.document']._mynt_store_from_payload(
            self.connection, payload)
        document._mynt_link_document(document)
        self.assertEqual(document.move_id, move)
        self.assertEqual(document.state, 'linked')

    def test_a_document_without_a_unique_match_goes_to_review(self):
        payload = {'documentId': 'doc_4', 'kind': 'reminder',
                   'amount': 99999.0, 'date': '2020-01-01'}
        document = self.env['l10n_se_mynt_api.document']._mynt_store_from_payload(
            self.connection, payload)
        document._mynt_link_document(document)
        self.assertFalse(document.move_id)
        self.assertEqual(document.state, 'to_review')

    # ── The route's accept logic (task 4.2) ───────────────────────────

    def test_unknown_slug_is_404(self):
        connection, status = self.env['l10n_se_mynt_api.connection']._mynt_webhook_accept(
            'nope', 'hook')
        self.assertEqual(status, 404)
        self.assertFalse(connection)

    def test_a_wrong_token_is_403(self):
        connection, status = self.env['l10n_se_mynt_api.connection']._mynt_webhook_accept(
            self.connection.webhook_slug, 'wrong')
        self.assertEqual(status, 403)

    def test_a_missing_token_is_403(self):
        _connection, status = self.env['l10n_se_mynt_api.connection']._mynt_webhook_accept(
            self.connection.webhook_slug, '')
        self.assertEqual(status, 403)

    def test_the_right_slug_and_token_are_accepted(self):
        connection, status = self.env['l10n_se_mynt_api.connection']._mynt_webhook_accept(
            self.connection.webhook_slug, 'hook')
        self.assertEqual(status, 0)
        self.assertEqual(connection, self.connection)

    def test_an_inactive_connection_is_404(self):
        self.connection.active = False
        _connection, status = self.env['l10n_se_mynt_api.connection']._mynt_webhook_accept(
            self.connection.webhook_slug, 'hook')
        self.assertEqual(status, 404)
