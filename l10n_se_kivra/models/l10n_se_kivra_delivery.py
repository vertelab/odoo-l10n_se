# -*- coding: utf-8 -*-
# Copyright 2026 Vertel Sverige AB (https://vertel.se)
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl.html).
"""The delivery of one message to Kivra.

A channel adapter for Kivra: it carries the same four concepts as a
message queue would — the stored payload + hash, the delivery status
(`sent` + `content_key`), the channel acknowledgement (webhooks) and the
payment (`settled`, which belongs to the accounting and not to the queue).
"""

import hashlib

from odoo import api, fields, models, _

DELIVERY_STATES = [
    ('draft', 'Draft'),
    ('sending', 'Sending'),
    ('sent', 'Sent'),
    ('error', 'Error'),
]


class L10nSeKivraDelivery(models.Model):
    _name = 'l10n_se_kivra.delivery'
    _description = 'Kivra Delivery'
    _inherit = ['mail.thread']
    _order = 'create_date desc, id desc'

    name = fields.Char(
        string="Reference", compute='_compute_name', store=True)
    move_id = fields.Many2one(
        'account.move', string="Invoice", index=True, ondelete='cascade')
    partner_id = fields.Many2one(
        'res.partner', string="Recipient", related='move_id.partner_id',
        store=True)
    connection_id = fields.Many2one(
        'l10n_se_kivra.connection', string="Connection", required=True,
        index=True, ondelete='restrict')
    company_id = fields.Many2one(
        'res.company', string="Company", related='connection_id.company_id',
        store=True)
    environment = fields.Selection(
        related='connection_id.environment', store=True,
        help="Which environment the delivery went to — a sandbox delivery "
             "must never be mistaken for a live one.")
    message_type = fields.Char(
        string="Message Type", default='invoice',
        help="The Kivra content type (`invoice`, `invoice.reminder`, "
             "`letter`, `salaryslip`, ...).")
    payload_kind = fields.Char(
        string="Payload Kind",
        help="Which payload builder produced the content.")
    payload_json = fields.Text(
        string="Payload",
        help="The exact JSON that was sent, kept so a retry sends the same "
             "bytes (Kivra's duplicate control is payload based).")
    payload_hash = fields.Char(string="Payload Hash", index=True)
    content_key = fields.Char(
        string="Content Key", index=True,
        help="Kivra's `kivra-objkey` header (hexadecimal).")
    http_status = fields.Integer(string="HTTP Status")
    error_code = fields.Char(string="Error Code")
    error_message = fields.Text(string="Error Message")
    correlation_id = fields.Char(string="Correlation ID")
    attempt_count = fields.Integer(string="Attempts", default=0)
    state = fields.Selection(
        DELIVERY_STATES, string="State", default='draft', index=True)
    sent_at = fields.Datetime(string="Sent At")

    @api.depends('move_id', 'message_type', 'state')
    def _compute_name(self):
        for delivery in self:
            delivery.name = '%s / %s' % (
                delivery.move_id.name or _("No invoice"),
                delivery.message_type or '')

    @staticmethod
    def make_hash(payload_json):
        return hashlib.sha256((payload_json or '').encode('utf-8')).hexdigest()

    def _sending_payload(self):
        """The payload to send: the stored one when the invoice is unchanged.

        A retry must be byte-identical to what Kivra saw the first time, so
        the stored JSON is reused as long as its hash is unchanged. When the
        invoice changed the caller builds a new payload (new hash) — which
        is a new delivery, and that is the point.
        """
        self.ensure_one()
        return self.payload_json
