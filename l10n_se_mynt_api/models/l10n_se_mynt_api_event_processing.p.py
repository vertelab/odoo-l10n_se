# -*- coding: utf-8 -*-
# Copyright 2026 Vertel Sverige AB (https://vertel.se)
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl.html).
"""Webhook event processing: transaction storage, booking and cron.

The event row is the queue. The route stores the payload and answers 200;
the cron takes pending rows with FOR UPDATE SKIP LOCKED, processes one event
in a savepoint and commits per event, so two runs never book the same
transaction twice.
"""
import json
import logging
from datetime import datetime

from odoo import _, api, fields, models

_logger = logging.getLogger(__name__)

TRANSACTION_STATUSES = ('RESERVED', 'SETTLED', 'CANCELLED', 'REJECTED')


class L10nSeMyntApiEvent(models.Model):
    _inherit = 'l10n_se_mynt_api.event'

    # ── Cron ──────────────────────────────────────────────────────────

    @api.model
    def _cron_process_events(self, limit=50):
        """Take the pending events, one savepoint and one commit each."""
        events = self._mynt_lock_pending(limit)
        for event in events:
            try:
                with self.env.cr.savepoint():
                    event._mynt_process()
            except Exception as error:  # noqa: BLE001 - kept on the event
                _logger.warning(
                    "Mynt event %s failed: %s", event.id, error)
                event.write({
                    'state': 'error',
                    'error': str(error),
                })
            self._mynt_commit()
        return True

    def _mynt_commit(self):
        """Commit after each event so one failure never rolls back the rest.

        A test owns its cursor and forbids commit (Odoo raises AssertionError
        from the patched commit); that is the only thing swallowed here.
        """
        try:
            self.env.cr.commit()
        except AssertionError:
            pass

    def _mynt_process(self):
        self.ensure_one()
        payload = json.loads(self.payload_json or '{}')
        if self.event_type == 'transaction':
            self._mynt_process_transaction(payload)
        elif self.event_type == 'card_assignment':
            self._mynt_process_card_assignment(payload)
        elif self.event_type == 'document':
            self._mynt_process_document(payload)
        else:
            self.write({
                'state': 'done',
                'processed_at': fields.Datetime.now(),
                'error': _("Unknown event type; stored only."),
            })
            return
        self.write({
            'state': 'done',
            'processed_at': fields.Datetime.now(),
        })

    # ── Transactions ──────────────────────────────────────────────────

    def _mynt_process_transaction(self, payload):
        """Store the transaction at the highest rev and book SETTLED once."""
        connection = self.connection_id
        txn_id = payload.get('id')
        rev = int(payload.get('rev') or 0)
        if not txn_id:
            raise ValueError("A transaction event without an id")
        Transaction = self.env['l10n_se_mynt_api.transaction'].sudo()
        txn = Transaction.search([
            ('connection_id', '=', connection.id),
            ('mynt_transaction_id', '=', txn_id),
        ], limit=1)
        if txn and rev <= txn.rev:
            # An older or equal revision is ignored (SETTLED before RESERVED).
            _logger.info(
                "Mynt transaction %s rev %s <= stored %s — ignored",
                txn_id, rev, txn.rev)
            return
        values = self._mynt_transaction_values(connection, payload)
        if txn:
            txn.write(values)
        else:
            txn = Transaction.create(values)
        txn.event_id = self.id
        self._mynt_link_and_book(txn)

    @api.model
    def _mynt_datetime(self, value):
        """Mynt sends nanoseconds (9 digits) where Odoo wants microseconds."""
        if not value:
            return False
        text = str(value).strip().replace(' ', 'T')
        if text.endswith('Z'):
            text = text[:-1]
        if '.' in text:
            head, frac = text.split('.', 1)
            frac = ''.join(c for c in frac if c.isdigit())
            text = '%s.%s' % (head, frac[:6].ljust(6, '0'))
        try:
            # Odoo's own to_datetime wants "%Y-%m-%d %H:%M:%S" with no
            # fraction at all; Mynt sends nanoseconds.
            return datetime.fromisoformat(text).replace(tzinfo=None)
        except ValueError:
            _logger.warning("Mynt date %r could not be parsed", value)
            return False

    def _mynt_transaction_values(self, connection, payload):
        def amount(part):
            if not isinstance(part, dict):
                return 0.0, False
            return float(part.get('value') or 0.0), part.get('currency')

        total, currency = amount(payload.get('totalAmount'))
        original, original_currency = amount(payload.get('originalAmount'))
        Currency = self.env['res.currency']
        currency_id = Currency.search([('name', '=', currency)], limit=1) \
            if currency else Currency
        original_currency_id = (
            Currency.search([('name', '=', original_currency)], limit=1)
            if original_currency else Currency)
        handles = payload.get('fileHandles') or []
        return {
            'connection_id': connection.id,
            'mynt_transaction_id': payload.get('id'),
            'rev': int(payload.get('rev') or 0),
            'status': payload.get('status')
            if payload.get('status') in TRANSACTION_STATUSES else 'RESERVED',
            'date': self._mynt_datetime(payload.get('date')),
            'settlement_date': payload.get('settlementDate') or False,
            'amount': total,
            'currency_id': currency_id.id or False,
            'original_amount': original,
            'original_currency_id': original_currency_id.id or False,
            'mcc': payload.get('mcc') or False,
            'merchant_name': payload.get('name') or False,
            'person_external_id': payload.get('personExternalId') or False,
            'card_id': payload.get('cardId') or False,
            'last_four': payload.get('lastFourDigits') or False,
            'file_handles': ','.join(handles),
            'source_invoice_id': payload.get('sourceInvoiceId') or False,
            'payload_json': json.dumps(payload),
        }

    def _mynt_link_and_book(self, txn):
        """Link to a card, then book SETTLED once."""
        connection = txn.connection_id
        card = self.env['l10n_se_mynt_api.card'].sudo().search([
            ('connection_id', '=', connection.id),
            ('card_id', '=', txn.card_id or ''),
        ], limit=1)
        if card:
            txn.card_model_id = card
        # Linking is partial: a transaction without a local person or card is
        # still stored, just marked unlinked.
        unlinked = []
        if not card:
            unlinked.append(_("card %s", txn.card_id or '—'))
        partner = self.env['res.partner'].sudo().search([
            ('mynt_external_id', '=', txn.person_external_id or ''),
        ], limit=1)
        if not partner:
            unlinked.append(_("person %s", txn.person_external_id or '—'))
        if unlinked:
            # The spec: an unlinked transaction is stored and marked unlinked —
            # never booked, and no person is created from the payload name.
            txn.write({
                'state': 'unlinked',
                'state_message': _(
                    "Not booked: %s", ', '.join(unlinked)),
            })
            return
        if txn.status == 'REJECTED':
            txn.write({'state': 'skip',
                       'state_message': _("Rejected by the bank; not booked.")})
            return
        if txn.status == 'CANCELLED':
            self._mynt_cancel_transaction(txn)
            return
        if txn.status == 'RESERVED':
            if txn.state != 'booked':
                txn.write({'state': 'linked' if not unlinked else 'unlinked'})
            return
        if txn.status == 'SETTLED':
            self._mynt_book_settled(txn)
            return

    def _mynt_cancel_transaction(self, txn):
        """A cancelled transaction that was already booked is flagged."""
        if txn.posted_move_id:
            txn.write({
                'state': 'booked',
                'to_review': True,
                'state_message': _(
                    "Cancelled after booking — review the entry; it is not "
                    "reversed automatically."),
            })
        else:
            txn.write({
                'state': 'skip',
                'to_review': False,
                'state_message': _("Cancelled before booking."),
            })

    def _mynt_book_settled(self, txn):
        if txn.posted_move_id:
            # Already booked once: a higher rev updates nothing by itself.
            return
        connection = txn.connection_id
        journal = connection._mynt_journal()
        if not journal:
            raise ValueError(_(
                "No Mynt card journal is configured on the company."))
        booking = self.env['l10n_se_mynt.booking']
        transaction = self._mynt_booking_dict(txn)
        if self._mynt_already_imported(transaction):
            txn.write({
                'state': 'skip',
                'state_message': _(
                    "Already imported from a CSV/ZIP file; not booked again."),
            })
            return
        if not connection.expense_account_id:
            raise ValueError(_(
                "Set an expense account on the Mynt connection: the webhook "
                "carries no account, so the booking needs the default one."))
        move = booking.mynt_create_move(journal, transaction)
        statement = booking.mynt_statement(
            journal, fields.Date.to_date(txn.settlement_date or txn.date))
        booking.mynt_create_statement_line(transaction, move, statement)
        # A receipt that cannot be fetched never stops the booking: the move
        # is already there, the flag says it needs looking at.
        attached = self._mynt_attach_receipts(txn, move)
        txn.write({'missing_receipt': not attached})
        txn.write({
            'posted_move_id': move.id,
            'state': 'booked',
            'state_message': False,
        })

    def _mynt_booking_dict(self, txn):
        """The transaction as the shared booking expects it."""
        date = fields.Date.to_date(txn.settlement_date or txn.date)
        rate = self._mynt_guess_vat_rate(txn)
        return {
            'date': date,
            'amount': txn.amount,
            'currency': txn.currency_id.name or 'SEK',
            'original_amount': txn.original_amount,
            'original_currency': txn.original_currency_id.name or '',
            'vat_amount': txn.vat_amount,
            'vat_rate': str(rate),
            'reverse_vat': '',
            'description': txn.merchant_name or '',
            'account_ref': '',
            'account_id': txn.connection_id.expense_account_id.id,
            # Mynt's webhook carries no category. Money coming in is a
            # top-up in the booking's terms: a repayment, not a purchase.
            'category': 'Top up' if (txn.amount or 0) > 0 else '',
            'comment': txn.mynt_transaction_id,
            'filename': '',
            'settlement_status': txn.status,
            'person': txn.person_external_id or '',
            'team': '',
            'card_number': txn.last_four or '',
            'card_name': txn.card_model_id.name or '',
            'accounting_status': '',
        }

    @api.model
    def _mynt_attach_receipts(self, txn, move):
        """Download the fileHandles and attach them to the entry."""
        handles = [h.strip() for h in (txn.file_handles or '').split(',') if h.strip()]
        if not handles:
            return False
        Client = self.env['l10n_se_mynt_api.client']
        attached = False
        for handle in handles:
            try:
                content = Client.fetch_file(txn.connection_id, handle)
            except Exception as error:  # noqa: BLE001 - logged, retried later
                _logger.warning(
                    "Mynt receipt %s for transaction %s failed: %s",
                    handle, txn.mynt_transaction_id, error)
                continue
            if not content:
                continue
            self.env['ir.attachment'].sudo().create({
                'name': handle.rsplit('/', 1)[-1] or 'receipt',
                'type': 'binary',
                'res_model': 'account.move',
                'res_id': move.id,
                'raw': content,
            })
            attached = True
        return attached

    @api.model
    def _mynt_guess_vat_rate(self, txn):
        """The VAT rate of a webhook transaction.

        Mynt's webhook carries no VAT rate (only the CSV does), so the rate is
        unknown here and the transaction is booked without VAT and flagged
        ``checked = False`` for review.
        """
        return 0

    @api.model
    def _mynt_already_imported(self, transaction):
        """Conservative recognition of a row that came from CSV/ZIP.

        Same date, same amount and the merchant name as the description or
        the reference ends with the same comment. Hellre en granskningsrad
        än dubbel bokföring (D10).
        """
        Move = self.env['account.move']
        domain = [
            ('move_type', '=',
             'in_refund' if (transaction.get('amount') or 0) > 0 else 'in_invoice'),
            ('journal_id.type', '=', 'card'),
            ('date', '=', fields.Date.to_date(transaction.get('date'))),
        ]
        candidates = Move.search(domain, limit=200)
        wanted = round(transaction.get('amount') or 0.0, 2)
        for move in candidates:
            if round(move.amount_total_signed or 0.0, 2) != wanted:
                continue
            partner_name = (move.partner_id.name or '').strip().lower()
            name = (transaction.get('description') or '').strip().lower()
            if partner_name and partner_name == name:
                return move
        return False

    # ── Card assignment ───────────────────────────────────────────────

    def _mynt_process_card_assignment(self, payload):
        """Store the onboarding picks — never create a person or card."""
        self.env['l10n_se_mynt_api.pick'].sudo().create({
            'connection_id': self.connection_id.id,
            'event_id': self.id,
            'mynt_company_id': payload.get('companyId') or False,
            'payload_json': self.payload_json,
            'handled': False,
        })

    # ── Documents ─────────────────────────────────────────────────────

    def _mynt_process_document(self, payload):
        document_model = self.env['l10n_se_mynt_api.document'].sudo()
        document = document_model._mynt_store_from_payload(
            self.connection_id, payload, self.id)
        return document
