# Copyright 2026 Vertel Sverige AB (https://vertel.se)
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl.html).
"""A received Billo webhook delivery.

The unique `webhook_id` is what makes the receiver idempotent: Billo
retries up to five times with the same `webhook-id`, and the payment must
never be applied twice.
"""

import json
import logging

from odoo import _, api, fields, models

_logger = logging.getLogger(__name__)

EVENT_STATES = [
    ('new', 'New'),
    ('processed', 'Processed'),
    ('ignored', 'Ignored'),
    ('error', 'Error'),
]

# Billo's webhook event types (docs/billo-kontrakt.md).
READ_EVENTS = ('InvoiceRead', 'ReceiptRead', 'LetterRead')
PAID_EVENT = 'InvoicePaid'
EVENT_TYPES = READ_EVENTS + (PAID_EVENT,)


class L10nSeBilloWebhookEvent(models.Model):
    _name = 'l10n_se_billo.webhook.event'
    _description = 'Billo Webhook Event'
    _order = 'create_date desc, id desc'

    name = fields.Char(string="Reference", compute='_compute_name', store=True)
    webhook_id = fields.Char(
        string="Webhook ID", required=True, index=True,
        help="The `webhook-id` header — one per delivery, kept on retry.")
    connection_id = fields.Many2one(
        'l10n_se_billo.connection', string="Connection", required=True,
        index=True, ondelete='cascade')
    event_type = fields.Char(
        string="Event Type", index=True,
        help="The `X-Billo-Event-Type` header: InvoiceRead, ReceiptRead, "
             "LetterRead or InvoicePaid.")
    payload_json = fields.Text(string="Payload")
    document_id = fields.Char(string="Document ID", index=True)
    remittance_string = fields.Char(string="Remittance String")
    amount = fields.Float(string="Amount")
    currency = fields.Char(string="Currency")
    state = fields.Selection(
        EVENT_STATES, string="State", default='new', index=True)
    message = fields.Text(string="Message")
    processed_at = fields.Datetime(string="Processed At")
    move_id = fields.Many2one(
        'account.move', string="Invoice", index=True, ondelete='set null')
    delivery_id = fields.Many2one(
        'l10n_se_billo.delivery', string="Delivery", index=True,
        ondelete='set null')

    _sql_constraints = [
        ('webhook_id_uniq', 'UNIQUE(webhook_id)',
         'One event per webhook delivery (webhook-id).'),
    ]

    @api.depends('webhook_id', 'event_type')
    def _compute_name(self):
        for event in self:
            event.name = '%s %s' % (event.event_type or '',
                                    event.webhook_id or '')

    # ── Ingest (task 6.2) ──────────────────────────────────────────

    @api.model
    def _from_payload(self, connection, webhook_id, event_type, payload):
        """Create (once) the event from a verified payload.

        Returns `(event, created)`. A repeated `webhook-id` returns the
        existing row and created=False — the retry is acknowledged but not
        applied again.
        """
        existing = self.search([('webhook_id', '=', webhook_id)], limit=1)
        if existing:
            return existing, False
        if isinstance(payload, (str, bytes)):
            raw = payload.decode('utf-8', errors='replace') \
                if isinstance(payload, bytes) else payload
            try:
                payload = json.loads(raw or '{}')
            except ValueError:
                payload = {}
        if not isinstance(payload, dict):
            payload = {}
        try:
            amount = float(payload.get('amount') or 0.0)
        except (TypeError, ValueError):
            amount = 0.0
        event = self.create({
            'webhook_id': webhook_id,
            'connection_id': connection.id,
            'event_type': event_type or payload.get('event_type'),
            'payload_json': json.dumps(payload),
            'document_id': payload.get('document_id'),
            'remittance_string': payload.get('remittance_string'),
            'amount': amount,
            'currency': payload.get('currency'),
        })
        return event, True

    # ── Processing (tasks 6.4–6.5) ────────────────────────────────

    @api.model
    def _cron_process(self):
        """Process the queued events after the 2xx has been sent."""
        events = self.search([('state', '=', 'new')])
        for event in events:
            try:
                event._process()
            except Exception as error:  # noqa: BLE001 - logged on the event
                event.write({
                    'state': 'error',
                    'message': str(error),
                    'processed_at': fields.Datetime.now()})
        return True

    def _process(self):
        self.ensure_one()
        if self.event_type in READ_EVENTS:
            self._process_read()
        elif self.event_type == PAID_EVENT:
            self._process_paid()
        else:
            self.write({
                'state': 'ignored',
                'message': _("Unknown Billo event type %s.",
                             self.event_type or ''),
                'processed_at': fields.Datetime.now()})

    def _process_read(self):
        """InvoiceRead / ReceiptRead / LetterRead: mark the document read."""
        self.ensure_one()
        delivery = self._match_delivery()
        if not delivery:
            self.write({
                'state': 'ignored',
                'message': _("No delivery matches the document id %s.",
                             self.document_id or ''),
                'processed_at': fields.Datetime.now()})
            return
        now = fields.Datetime.now()
        delivery.write({'read_at': now})
        if delivery.move_id:
            delivery.move_id.message_post(body=_(
                "Billo: the invoice was read by the recipient."))
        self.write({
            'delivery_id': delivery.id,
            'move_id': delivery.move_id.id if delivery.move_id else False,
            'state': 'processed',
            'message': _("Marked the delivery as read."),
            'processed_at': now})

    def _process_paid(self):
        """InvoicePaid: match on the OCR reference and the amount."""
        self.ensure_one()
        move = self._match_invoice()
        if not move:
            self.write({
                'state': 'error',
                'message': _(
                    "No invoice matches the reference %s.",
                    self.remittance_string or ''),
                'processed_at': fields.Datetime.now()})
            return
        self.move_id = move.id
        delivery = self._match_delivery(move=move)
        if delivery:
            self.delivery_id = delivery.id
        self._register_payment(move)

    def _match_delivery(self, move=None):
        """The delivery the event's `document_id` belongs to."""
        self.ensure_one()
        if not self.document_id:
            return self.env['l10n_se_billo.delivery']
        delivery = self.env['l10n_se_billo.delivery'].search([
            ('object_key', '=', self.document_id),
            ('connection_id', '=', self.connection_id.id)],
            order='id desc', limit=1)
        if delivery:
            return delivery
        # Billo's `document_id` may also be the delivery's own id.
        try:
            delivery_id = int(self.document_id)
        except (TypeError, ValueError):
            delivery_id = 0
        if delivery_id:
            delivery = self.env['l10n_se_billo.delivery'].browse(delivery_id)
            if delivery.exists() and delivery.connection_id == \
                    self.connection_id:
                return delivery
        return self.env['l10n_se_billo.delivery']

    def _match_invoice(self):
        """Match the remittance string against the invoice's OCR number.

        The amount is checked too: a payment with the same amount but
        another reference is not booked.
        """
        self.ensure_one()
        if not self.remittance_string:
            return self.env['account.move']
        move = self.env['account.move'].search([
            ('ocr_number', '=', self.remittance_string),
            ('move_type', '=', 'out_invoice'),
            ('state', '=', 'posted')], order='id desc', limit=1)
        if not move:
            return self.env['account.move']
        if self.amount and abs(move.amount_residual - self.amount) > 0.005:
            return self.env['account.move']
        return move

    def _register_payment(self, move):
        """Book the paid invoice on the invoice itself."""
        self.ensure_one()
        if self.currency and self.currency != 'SEK':
            self.write({
                'state': 'error',
                'message': _("Billo paid in %s — not booked.", self.currency),
                'processed_at': fields.Datetime.now()})
            return
        if move.amount_residual <= 0:
            self.write({
                'state': 'ignored',
                'message': _("The invoice is already paid."),
                'processed_at': fields.Datetime.now()})
            return
        journal = self._payment_journal(move)
        payment_register = self.env['account.payment.register'].with_context(
            active_model='account.move', active_ids=move.ids).create({
                'amount': self.amount or move.amount_residual,
                'journal_id': journal.id if journal else False,
                'payment_date': self._event_date() or fields.Date.context_today(
                    self),
            })
        payment_register.action_create_payments()
        move.message_post(body=_(
            "Billo payment: %(amount)s %(currency)s (reference "
            "%(reference)s).", amount=self.amount,
            currency=self.currency or '', reference=self.remittance_string or ''))
        self.write({
            'state': 'processed',
            'message': _("Payment registered on the invoice."),
            'processed_at': fields.Datetime.now()})

    def _payment_journal(self, move):
        """A journal that can take an inbound payment for this company."""
        journals = self.env['account.journal'].search([
            ('company_id', '=', move.company_id.id),
            ('type', 'in', ('bank', 'cash'))])
        for journal in journals:
            if journal.inbound_payment_method_line_ids:
                return journal
        return move.journal_id

    def _event_date(self):
        self.ensure_one()
        try:
            payload = json.loads(self.payload_json or '{}')
        except ValueError:
            return False
        value = payload.get('pay_date')
        if not value:
            return False
        try:
            return fields.Date.to_date(value)
        except ValueError:
            return False
