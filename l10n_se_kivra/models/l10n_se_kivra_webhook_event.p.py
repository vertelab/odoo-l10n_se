# -*- coding: utf-8 -*-
# Copyright 2026 Vertel Sverige AB (https://vertel.se)
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl.html).
"""A received Kivra webhook delivery.

The unique `webhook_id` + `event_id` is what makes the receiver idempotent:
Kivra retries the same delivery up to ten times, and the payment must never
be applied twice.
"""

import json

from odoo import api, fields, models, _
from odoo.exceptions import ValidationError

EVENT_STATES = [
    ('new', 'New'),
    ('processed', 'Processed'),
    ('ignored', 'Ignored'),
    ('error', 'Error'),
]


class L10nSeKivraWebhookEvent(models.Model):
    _name = 'l10n_se_kivra.webhook.event'
    _description = 'Kivra Webhook Event'
    _order = 'create_date desc, id desc'

    name = fields.Char(string="Reference", compute='_compute_name', store=True)
    webhook_id = fields.Char(
        string="Webhook ID", required=True, index=True,
        help="The `webhook-id` header — one per delivery.")
    event_id = fields.Char(
        string="Event ID", index=True,
        help="The `id` inside the payload.")
    connection_id = fields.Many2one(
        'l10n_se_kivra.connection', string="Connection", required=True,
        index=True, ondelete='cascade')
    type = fields.Char(string="Notification Type", index=True)
    payment_event = fields.Char(string="Payment Event")
    payload_json = fields.Text(string="Payload")
    amount = fields.Float(string="Amount")
    currency = fields.Char(string="Currency")
    remittance_string = fields.Char(string="Remittance String")
    content_key = fields.Char(string="Content Key")
    state = fields.Selection(
        EVENT_STATES, string="State", default='new', index=True)
    message = fields.Text(string="Message")
    processed_at = fields.Datetime(string="Processed At")
    move_id = fields.Many2one(
        'account.move', string="Invoice", index=True, ondelete='set null')

    _sql_constraints = [
        ('webhook_event_uniq', 'UNIQUE(webhook_id, event_id)',
         'One event per webhook delivery and event id.'),
    ]

    @api.depends('webhook_id', 'type', 'payment_event')
    def _compute_name(self):
        for event in self:
            event.name = '%s %s' % (
                event.type or '', event.payment_event or '')

    # ── Processing (tasks 7.4–7.5) ──────────────────────────────────

    def _cron_process(self):
        """Process the queued events after the 200 has been sent."""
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
        for event in self:
            if event.type == 'payment_callback':
                event._process_payment_callback()
            elif event.type == 'invoice_declined':
                # invoice.renewal / invoice.donation — not our `invoice`
                # type: log it and leave the invoice alone.
                event.write({
                    'state': 'ignored',
                    'message': _("Invoice declined (not an invoice type "
                                 "this module sends)."),
                    'processed_at': fields.Datetime.now()})
            else:
                event.write({
                    'state': 'ignored',
                    'message': _("Unknown notification type %s.",
                                 event.type),
                    'processed_at': fields.Datetime.now()})

    def _process_payment_callback(self):
        """`settled` books the payment; `scheduled`/`failed` only log."""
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
        if self.payment_event == 'settled':
            self._register_payment(move)
        elif self.payment_event in ('scheduled', 'failed'):
            move.message_post(body=_(
                "Kivra payment %(event)s for %(amount)s %(currency)s "
                "(reference %(reference)s).",
                event=self.payment_event, amount=self.amount,
                currency=self.currency or '',
                reference=self.remittance_string or ''))
            self.write({
                'state': 'processed',
                'message': _("Payment event %s logged.", self.payment_event),
                'processed_at': fields.Datetime.now()})
        else:
            self.write({
                'state': 'ignored',
                'message': _("Unknown payment event %s.", self.payment_event),
                'processed_at': fields.Datetime.now()})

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
        """Book the settled payment on the invoice."""
        self.ensure_one()
        if self.currency and self.currency != 'SEK':
            self.write({
                'state': 'error',
                'message': _("Kivra settled payment in %s — not booked.",
                             self.currency),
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
                'payment_date': self._event_date(),
            })
        payment_register.action_create_payments()
        move.message_post(body=_(
            "Kivra payment settled: %(amount)s %(currency)s "
            "(reference %(reference)s).",
            amount=self.amount, currency=self.currency or '',
            reference=self.remittance_string or ''))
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
        value = (payload.get('data') or {}).get('pay_date')
        if not value:
            return False
        from odoo import fields as _fields
        try:
            return _fields.Date.to_date(value)
        except ValueError:
            return False

    @api.model
    def _from_payload(self, connection, webhook_id, payload):
        """Create (once) the event from a verified payload."""
        data = payload.get('data') or {}
        event_id = payload.get('id') or webhook_id
        existing = self.search([
            ('webhook_id', '=', webhook_id),
            ('event_id', '=', event_id)], limit=1)
        if existing:
            return existing, False
        try:
            amount = float(data.get('amount') or 0.0)
        except (TypeError, ValueError):
            amount = 0.0
        event = self.create({
            'webhook_id': webhook_id,
            'event_id': event_id,
            'connection_id': connection.id,
            'type': payload.get('type'),
            'payment_event': data.get('payment_event'),
            'payload_json': json.dumps(payload),
            'amount': amount,
            'currency': data.get('currency'),
            'remittance_string': data.get('remittance_string'),
            'content_key': data.get('content_key'),
        })
        return event, True
