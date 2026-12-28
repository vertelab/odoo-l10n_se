# -*- coding: utf-8 -*-
# Copyright 2026 Vertel Sverige AB (https://vertel.se)
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl.html).
import logging

from odoo import api, fields, models

_logger = logging.getLogger(__name__)

KINDS = [
    ('credit_invoice', 'Credit Invoice'),
    ('reminder', 'Reminder'),
    ('topup_receipt', 'Top-up Receipt'),
]


class L10nSeMyntApiDocument(models.Model):
    """A document Mynt sends by webhook: credit invoice, reminder or top-up
    receipt, always with a reference to a PDF.

    The PDF is stored as an attachment and linked to the accounting entry
    when there is an unambiguous match; otherwise it waits in the review
    list.
    """
    _name = 'l10n_se_mynt_api.document'
    _description = 'Mynt Document'
    _order = 'date desc, id desc'
    _inherit = ['mail.thread']

    connection_id = fields.Many2one(
        'l10n_se_mynt_api.connection', string="Connection", required=True,
        index=True, ondelete='cascade')
    company_id = fields.Many2one(
        'res.company', related='connection_id.company_id', store=True)
    event_id = fields.Many2one('l10n_se_mynt_api.event', string="Event")
    kind = fields.Selection(KINDS, string="Kind", required=True)
    mynt_document_id = fields.Char(
        string="Mynt Document Id", required=True, index=True)
    pdf_url = fields.Char(string="PDF Reference")
    amount = fields.Monetary(
        string="Amount", currency_field='currency_id')
    currency_id = fields.Many2one(
        'res.currency', string="Currency",
        default=lambda self: self.env.company.currency_id)
    date = fields.Date(string="Date")
    source_invoice_id = fields.Char(string="Source Invoice Id")
    attachment_id = fields.Many2one('ir.attachment', string="PDF")
    move_id = fields.Many2one(
        'account.move', string="Accounting Entry", index=True)
    state = fields.Selection([
        ('waiting', 'Waiting for document'),
        ('fetched', 'Document fetched'),
        ('linked', 'Linked to entry'),
        ('to_review', 'Needs review'),
    ], string="State", default='waiting', tracking=True)

    _sql_constraints = [
        ('connection_document_uniq',
         'UNIQUE(connection_id, mynt_document_id, kind)',
         'A document is stored once per connection.'),
    ]

    @api.depends('mynt_document_id')
    def _compute_display_name(self):
        for record in self:
            record.display_name = '%s %s' % (
                dict(KINDS).get(record.kind, record.kind or ''),
                record.mynt_document_id or '')
