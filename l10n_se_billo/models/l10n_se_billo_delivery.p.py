# Copyright 2026 Vertel Sverige AB (https://vertel.se)
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl.html).
"""The delivery of one message to Billo.

A channel adapter for Billo: it carries the same four concepts as a message
queue would — the stored payload + hash, the delivery status (`sent` +
`billo-objkey`), the channel acknowledgement (webhooks) and the payment
(`paid_at`, which belongs to the accounting and not to the queue).
"""

import hashlib
from datetime import timedelta

from odoo import _, api, fields, models
from odoo.exceptions import UserError

DELIVERY_STATES = [
    ('draft', 'Draft'),
    ('sending', 'Sending'),
    ('sent', 'Sent'),
    ('error', 'Error'),
]


class L10nSeBilloDelivery(models.Model):
    _name = 'l10n_se_billo.delivery'
    _description = 'Billo Delivery'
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
        'l10n_se_billo.connection', string="Connection", required=True,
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
        help="The Billo content type (`invoice`, `letter`, "
             "`letter.salary`, ...).")
    payload_json = fields.Text(
        string="Payload",
        help="The exact JSON that was sent, kept so a retry sends the same "
             "bytes (Billo's duplicate control is payload based).")
    payload_hash = fields.Char(string="Payload Hash", index=True)
    object_key = fields.Char(
        string="Object Key", index=True,
        help="Billo's `billo-objkey` header (hexadecimal).")
    http_status = fields.Integer(string="HTTP Status")
    error_code = fields.Char(string="Error Code")
    error_message = fields.Text(string="Error Message")
    attempt_count = fields.Integer(string="Attempts", default=0)
    state = fields.Selection(
        DELIVERY_STATES, string="State", default='draft', index=True)
    sent_at = fields.Datetime(string="Sent At")
    read_at = fields.Datetime(string="Read At")
    paid_at = fields.Datetime(string="Paid At")

    @api.depends('move_id', 'message_type', 'state')
    def _compute_name(self):
        for delivery in self:
            delivery.name = '%s / %s' % (
                delivery.move_id.name or _("No invoice"),
                delivery.message_type or '')

    @staticmethod
    def make_hash(payload_json):
        return hashlib.sha256((payload_json or '').encode('utf-8')).hexdigest()

    @api.model_create_multi
    def create(self, vals_list):
        """A stored payload always carries its hash (design D5)."""
        for vals in vals_list:
            if vals.get('payload_json') and not vals.get('payload_hash'):
                vals['payload_hash'] = self.make_hash(vals['payload_json'])
        return super().create(vals_list)

    def _sending_payload(self):
        """The payload to send: the stored one when the invoice is unchanged.

        A retry must be byte-identical to what Billo saw the first time, so
        the stored JSON is reused as long as its hash is unchanged. When the
        invoice changed the caller builds a new payload (new hash) — which
        is a new delivery, and that is the point.
        """
        self.ensure_one()
        return self.payload_json

    # ── Rate limit (task 4.6) ─────────────────────────────────────────

    @api.model
    def _check_rate_limit(self, partner, limit=50, window_minutes=1):
        """Billo takes 50 contents per recipient and minute."""
        if not partner:
            return True
        window_start = fields.Datetime.now() - timedelta(
            minutes=window_minutes)
        recent = self.search_count([
            ('partner_id', '=', partner.id),
            ('state', '=', 'sent'),
            ('sent_at', '>=', window_start)])
        if recent >= limit:
            raise UserError(_(
                "Billo takes at most %(limit)s contents per recipient and "
                "minute; %(partner)s already has %(count)s in the last "
                "minute.", limit=limit, partner=partner.display_name,
                count=recent))
        return True
