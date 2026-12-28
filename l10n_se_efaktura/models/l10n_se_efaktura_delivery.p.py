# Copyright 2026 Vertel Sverige AB (https://vertel.se)
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl.html).
"""The delivery of one invoice as e-faktura (design D4).

One row per invoice. It carries the same four concepts as a message queue:
the stored file + hash, whether it was delivered, whether it was rejected
(with the Bankgirot code) and whether it was paid. The invoice is never
sent twice, and a delivered invoice cannot be queued again.
"""

import hashlib

from odoo import _, api, fields, models

DELIVERY_STATES = [
    ('queued', 'Queued'),
    ('sent', 'Sent'),
    ('delivered', 'Delivered'),
    ('rejected', 'Rejected'),
    ('printed', 'Printed'),
]

# An invoice that already left the building cannot be queued again.
FINAL_STATES = ('sent', 'delivered', 'rejected', 'printed')


class L10nSeEfakturaDelivery(models.Model):
    _name = 'l10n_se_efaktura.delivery'
    _description = 'e-faktura Delivery'
    _inherit = ['mail.thread']
    _order = 'create_date desc, id desc'

    name = fields.Char(
        string="Reference", compute='_compute_name', store=True)
    move_id = fields.Many2one(
        'account.move', string="Invoice", required=True, index=True,
        ondelete='cascade')
    partner_id = fields.Many2one(
        'res.partner', string="Recipient", related='move_id.partner_id',
        store=True)
    connection_id = fields.Many2one(
        'l10n_se_efaktura.connection', string="Connection", required=True,
        index=True, ondelete='restrict')
    company_id = fields.Many2one(
        'res.company', string="Company", related='connection_id.company_id',
        store=True)
    environment = fields.Selection(
        related='connection_id.environment', store=True,
        help="Which environment the delivery went to — a test delivery "
             "must never be mistaken for a live one.")
    batch_id = fields.Many2one(
        'l10n_se_efaktura.batch', string="File", index=True,
        ondelete='set null')
    section_id = fields.Char(
        string="Section", help="section/@id in the file (max 15 chars).")
    document_id = fields.Char(
        string="Document", help="document/@id = invoice/@id (the OCR).")
    document_type = fields.Char(string="Document Type")

    # ── The file that was sent ────────────────────────────────────────
    file_hash = fields.Char(
        string="File Hash", index=True,
        help="SHA-256 of the exact bytes of the file the invoice was sent "
             "in, so a transport error can resend the same bytes.")
    status = fields.Selection(
        DELIVERY_STATES, string="Status", default='queued', index=True)
    error_code = fields.Char(
        string="Error Code",
        help="Bankgirot's four character status code (VBxx/VSxx/VDxx).")
    error_text = fields.Text(string="Error Text")
    error_level = fields.Selection(
        [('batch', 'File'), ('section', 'Section'), ('document', 'Document'),
         ('transport', 'Transport')],
        string="Error Level")
    sent_at = fields.Datetime(string="Sent At")
    delivered_at = fields.Datetime(string="Delivered At")
    rejected_at = fields.Datetime(string="Rejected At")
    printed_at = fields.Datetime(string="Printed At")
    attempt_count = fields.Integer(string="Attempts", default=0)

    @api.depends('move_id', 'document_type')
    def _compute_name(self):
        for delivery in self:
            delivery.name = '%s / %s' % (
                delivery.move_id.name or _("No invoice"),
                delivery.document_type or '')

    @staticmethod
    def make_hash(data):
        """SHA-256 of the bytes (or the text encoded as ISO-8859-1)."""
        if isinstance(data, str):
            data = data.encode('iso-8859-1', errors='replace')
        return hashlib.sha256(data or b'').hexdigest()

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('status') is None:
                vals['status'] = 'queued'
        return super().create(vals_list)

    def write(self, vals):
        """A delivery that left `queued` must not silently go back."""
        if 'status' in vals and vals['status'] == 'queued':
            for delivery in self:
                if delivery.status in FINAL_STATES:
                    continue
        return super().write(vals)

    # ── Guards ────────────────────────────────────────────────────────

    @api.model
    def _queued_for(self, move, connection):
        """An existing queued/sent delivery for this invoice and connection.

        Task 6.5: the same invoice is never put in two files, and a
        delivered invoice is never sent again.
        """
        return self.search([
            ('move_id', '=', move.id),
            ('connection_id', '=', connection.id),
            ('status', 'in', ('queued', 'sent') + FINAL_STATES),
        ], limit=1)

    @api.model
    def _active_for(self, move, connection):
        """A delivery that blocks a new one: queued or already final."""
        return self.search([
            ('move_id', '=', move.id),
            ('connection_id', '=', connection.id),
            ('status', '!=', 'rejected'),
        ], limit=1)
