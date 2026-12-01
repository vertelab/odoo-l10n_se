# -*- coding: utf-8 -*-
# Copyright (C) 2026 Vertel Sverige AB
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).
"""A report tree for SRU, on top of account.report.

`account.financial.report` was an Enterprise model that Odoo 18 CE no longer
ships. The SRU export (account.sru.declaration) is built on it: it walks a
tree of nodes, matches move lines per node, and writes each node's
`field_code` into BLANKETTER.SRU.

The Swedish financial reports themselves were ported to `account.report`
(commit 291228a). What was left was this: the SRU side still needs a tree
with per-node SRU metadata — `sru`, `field_code`, `field_code_neg`, `sign`,
`level` — which `account.report.line` does not carry.

So this is deliberately the *smallest* model that satisfies sru.py, not a
reimplementation of the Enterprise one:

    name, parent_id, type, sign, sequence, level,
    account_ids, tax_ids, sru, field_code, field_code_neg, display_detail

It is populated by the SRU import wizard from Skatteverket's own B/R file,
exactly as before. Nothing else reads it.
"""

from odoo import fields, models, _


class AccountFinancialReport(models.Model):
    _name = 'account.financial.report'
    _description = 'Financial Report (SRU tree)'
    _order = 'sequence, id'
    _parent_store = True

    name = fields.Char(string=_('Name'), required=True, translate=True)
    parent_id = fields.Many2one(
        comodel_name='account.financial.report',
        string=_('Parent'),
        index=True,
        ondelete='cascade',
    )
    parent_path = fields.Char(index=True)
    child_ids = fields.One2many(
        comodel_name='account.financial.report',
        inverse_name='parent_id',
        string=_('Children'),
    )
    type = fields.Selection(
        selection=[
            ('accounts', 'Accounts'),
            ('sum', 'Sum'),
            ('account_type', 'Account Type'),
        ],
        string=_('Type'),
        default='accounts',
        required=True,
        help=_('"Accounts" is a leaf that holds accounts; "sum" is a heading '
             'whose value comes from its children.'),
    )
    # Odoo 18 rejects non-string selection keys ("innehåller ett icke
    # str-värde/etikett i urvalet"). The legacy model used (1, -1) ints;
    # keep the ints in the code that reads this field and store them as
    # strings here. sru.py compares against 1/-1, so `sign_int` is what it
    # should use — see the helper below.
    sign = fields.Selection(
        selection=[('1', 'Positive'), ('-1', 'Negative')],
        string=_('Sign'),
        default='1',
        required=True,
        help=_('Whether this line adds to or subtracts from its parent.'),
    )

    @property
    def sign_int(self):
        """The sign as the int sru.py compares against."""
        self.ensure_one()
        return int(self.sign or '1')
    sequence = fields.Integer(default=10)
    level = fields.Integer(
        string=_('Level'),
        compute='_compute_level',
        store=True,
        readonly=False,
    )
    account_ids = fields.Many2many(
        comodel_name='account.account',
        relation='account_financial_report_account_rel',
        column1='report_id',
        column2='account_id',
        string=_('Accounts'),
    )
    tax_ids = fields.Many2many(
        comodel_name='account.tax',
        relation='account_financial_report_tax_rel',
        column1='report_id',
        column2='tax_id',
        string=_('Taxes'),
        help=_('Lines are matched on tax as well as on account — a VAT report '
             'row is a tax, not an account.'),
    )
    sru = fields.Char(
        string=_('SRU Code'),
        help=_('The SRU box this line feeds, e.g. 3.24. Used by the SRU export '
             'for the 3.26/3.27 profit/loss pair.'),
    )
    field_code = fields.Char(
        string=_('Field Code'),
        help=_('The #UPPGIFT field code written to BLANKETTER.SRU.'),
    )
    field_code_neg = fields.Char(
        string=_('Field Code (negative)'),
        help=_('Field code used when the amount is negative, if the blankett '
             'has a separate box for it.'),
    )
    display_detail = fields.Selection(
        selection=[
            ('no_detail', 'No detail'),
            ('detail_flat', 'Detail flat'),
            ('detail_with_hierarchy', 'Detail with hierarchy'),
        ],
        string=_('Display Detail'),
        default='no_detail',
    )

    _sql_constraints = [
        (
            'name_parent_uniq',
            'unique(name, parent_id)',
            'A report line name must be unique within its parent.',
        ),
    ]

    def _compute_level(self):
        for record in self:
            record.level = len(record.parent_path.split('/')) - 2 \
                if record.parent_path else 0
