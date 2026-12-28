# -*- coding: utf-8 -*-
# Copyright 2026 Vertel Sverige AB (https://vertel.se)
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl.html).
import logging

from odoo import api, fields, models

_logger = logging.getLogger(__name__)

STATUSES = [
    ('RESERVED', 'Reserved'),
    ('SETTLED', 'Settled'),
    ('CANCELLED', 'Cancelled'),
    ('REJECTED', 'Rejected'),
]


class L10nSeMyntApiTransaction(models.Model):
    _name = 'l10n_se_mynt_api.transaction'
    _description = 'Mynt Card Transaction'
    _order = 'date desc, id desc'

    connection_id = fields.Many2one(
        'l10n_se_mynt_api.connection', string="Connection", required=True,
        index=True, ondelete='cascade')
    company_id = fields.Many2one(
        'res.company', string="Company", related='connection_id.company_id',
        store=True, index=True)

    mynt_transaction_id = fields.Char(
        string="Mynt Transaction Id", required=True, index=True)
    rev = fields.Integer(string="Revision", default=0)
    status = fields.Selection(STATUSES, string="Status", index=True)

    date = fields.Datetime(string="Date")
    settlement_date = fields.Date(string="Settlement Date")
    amount = fields.Monetary(
        string="Amount", currency_field='currency_id',
        help="Signed relative to the account: negative when money leaves it.")
    currency_id = fields.Many2one('res.currency', string="Currency")
    original_amount = fields.Monetary(
        string="Original Amount", currency_field='original_currency_id')
    original_currency_id = fields.Many2one('res.currency', string="Original Currency")
    vat_amount = fields.Monetary(
        string="VAT Amount", currency_field='currency_id',
        help="Mynt's VAT amount; same sign as the amount.")
    vat_rate = fields.Char(string="VAT Rate")
    mcc = fields.Char(string="MCC")
    merchant_name = fields.Char(string="Merchant")
    person_external_id = fields.Char(string="Person External Id")
    card_id = fields.Char(string="Mynt Card Id")
    last_four = fields.Char(string="Last Four Digits")
    file_handles = fields.Char(
        string="Receipt Files", help="Comma-separated file handles from Mynt.")
    source_invoice_id = fields.Char(string="Source Invoice Id")
    payload_json = fields.Text(string="Payload")

    event_id = fields.Many2one('l10n_se_mynt_api.event', string="Event")
    card_model_id = fields.Many2one(
        'l10n_se_mynt_api.card', string="Card", index=True)
    posted_move_id = fields.Many2one(
        'account.move', string="Posted Entry", readonly=True, copy=False)
    to_review = fields.Boolean(
        string="Needs Review", readonly=True, copy=False,
        help="A cancelled transaction that was already booked is flagged "
             "for review — it is never silently reversed.")
    missing_receipt = fields.Boolean(
        string="Missing Receipt", readonly=True, copy=False)
    state = fields.Selection([
        ('new', 'New'),
        ('linked', 'Linked'),
        ('booked', 'Booked'),
        ('unlinked', 'Unlinked'),
        ('skip', 'Not booked'),
        ('error', 'Error'),
    ], string="State", default='new', readonly=True, copy=False, tracking=True)
    state_message = fields.Char(string="State Message", readonly=True, copy=False)

    _sql_constraints = [
        ('connection_transaction_uniq',
         'UNIQUE(connection_id, mynt_transaction_id)',
         'A transaction is stored once per connection.'),
    ]

    @api.depends('merchant_name', 'mynt_transaction_id', 'status')
    def _compute_display_name(self):
        for rec in self:
            rec.display_name = '%s %s' % (
                rec.merchant_name or rec.mynt_transaction_id or '',
                rec.status or '')
