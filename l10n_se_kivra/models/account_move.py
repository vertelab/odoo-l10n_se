# -*- coding: utf-8 -*-
# Copyright 2026 Vertel Sverige AB (https://vertel.se)
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl.html).

import base64
import json

from odoo import api, fields, models, _
from odoo.exceptions import UserError

from odoo.tools import str2bool


class AccountMove(models.Model):
    _inherit = 'account.move'

    kivra_delivery_ids = fields.One2many(
        'l10n_se_kivra.delivery', 'move_id', string="Kivra Deliveries")
    kivra_delivery_count = fields.Integer(
        string="Number of Kivra Deliveries",
        compute='_compute_kivra_delivery_count')
    kivra_content_key = fields.Char(
        string="Kivra Content Key", compute='_compute_kivra_delivery_count',
        store=True, index=True,
        help="The content key of the last successful delivery.")
    kivra_delivery_state = fields.Selection(
        [('none', 'Not sent'), ('sent', 'Sent'), ('error', 'Error')],
        string="Kivra Status", compute='_compute_kivra_delivery_count')

    @api.depends('kivra_delivery_ids.state', 'kivra_delivery_ids.content_key')
    def _compute_kivra_delivery_count(self):
        for move in self:
            deliveries = move.kivra_delivery_ids
            move.kivra_delivery_count = len(deliveries)
            sent = deliveries.filtered(lambda d: d.state == 'sent')
            last = sent[:1] or deliveries[:1]
            move.kivra_content_key = last.content_key or False
            if sent:
                move.kivra_delivery_state = 'sent'
            elif deliveries.filtered(lambda d: d.state == 'error'):
                move.kivra_delivery_state = 'error'
            else:
                move.kivra_delivery_state = 'none'

    def _kivra_sent_delivery(self):
        """An already sent delivery — never send the same invoice twice."""
        self.ensure_one()
        return self.kivra_delivery_ids.filtered(lambda d: d.state == 'sent')[:1]

    # ── Payloads ──────────────────────────────────────────────────────

    def _kivra_invoice_payload(self, connection, recipient, pdf_values,
                               payload_builder, content_type='invoice'):
        """The `invoice` payload: PDF + payment details with SE_OCR.

        The amount is the remaining amount (`amount_residual`), the
        reference is the invoice's own OCR number — the same number that is
        printed on the PDF (l10n_se_ocr).
        """
        self.ensure_one()
        pdf_bytes = pdf_values.get('raw')
        if not pdf_bytes:
            raise UserError(_(
                "%s has no rendered PDF to send to Kivra.", self.name))
        parts = [payload_builder.pdf_part(
            pdf_values.get('name') or '%s.pdf' % (self.name or 'invoice'),
            pdf_bytes)]
        payment = None
        if content_type in ('invoice', 'invoice.reminder',
                            'invoice.paymentnotice', 'invoice.renewal',
                            'invoice.debtcampaign',
                            'invoice.debtcollection'):
            payment = payload_builder.payment_details(
                connection,
                amount=self.amount_residual,
                due_date=self.invoice_date_due or self.invoice_date,
                reference=self.ocr_number or '')
        subject = _("Invoice %s", self.name or '')
        return payload_builder.build(
            connection, content_type, recipient, subject, parts,
            payment=payment)

    def _kivra_reminder_payload(self, connection, recipient, pdf_bytes,
                                payload_builder):
        """The `invoice.reminder` payload: same OCR as the invoice."""
        self.ensure_one()
        parts = [payload_builder.pdf_part(
            '%s-reminder.pdf' % (self.name or 'invoice'), pdf_bytes)]
        payment = payload_builder.payment_details(
            connection,
            amount=self.amount_residual,
            due_date=self.invoice_date_due or self.invoice_date,
            reference=self.ocr_number or '')
        return payload_builder.build(
            connection, 'invoice.reminder', recipient,
            _("Reminder %s", self.name or ''), parts, payment=payment)

    def send_reminder(self, connection=None, pdf_bytes=None):
        """Send an `invoice.reminder` for this invoice (design D5).

        The scheduling of reminders belongs to `account_due_reminder`; this
        module has no reminder cron. This is the channel the reminder step
        will call.
        """
        self.ensure_one()
        connection = connection or self.company_id._kivra_connection()
        if not connection:
            raise UserError(_("No active Kivra connection."))
        payload_builder = self.env['l10n_se_kivra.payload']
        client = self.env['l10n_se_kivra.client']
        recipient = self.partner_id._kivra_match(connection)
        if not recipient:
            raise UserError(_(
                "The recipient of %s is not in Kivra.", self.name))
        if pdf_bytes is None:
            pdf_bytes = self.invoice_pdf_report_file or b''
        payload = self._kivra_reminder_payload(
            connection, recipient, pdf_bytes, payload_builder)
        payload_json = json.dumps(payload)
        delivery = self.env['l10n_se_kivra.delivery'].create({
            'move_id': self.id,
            'connection_id': connection.id,
            'message_type': 'invoice.reminder',
            'payload_kind': 'invoice.reminder',
            'payload_json': payload_json,
            'payload_hash': self.env['l10n_se_kivra.delivery'].make_hash(
                payload_json),
            'state': 'sending',
            'attempt_count': 1,
        })
        content_key, response = client.post_content(connection, payload)
        delivery.write({
            'state': 'sent',
            'content_key': content_key,
            'http_status': response.status_code,
            'sent_at': fields.Datetime.now(),
        })
        return delivery

    def action_kivra_deliveries(self):
        """Smart button: the deliveries of this invoice."""
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': _('Kivra Deliveries'),
            'res_model': 'l10n_se_kivra.delivery',
            'view_mode': 'list,form',
            'domain': [('move_id', '=', self.id)],
            'context': {'default_move_id': self.id},
        }
