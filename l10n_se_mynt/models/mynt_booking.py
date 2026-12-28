# -*- coding: utf-8 -*-
# Copyright 2026 Vertel Sverige AB (https://vertel.se)
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl.html).
"""Shared card transaction booking for Mynt.

The CSV/ZIP import in the wizard and the Partner API webhook both turn a Mynt
transaction into the same accounting: an ``account.card.statement`` per month,
one ``account.move`` per transaction and an ``account.card.statement.line``
linking the two. The mapping lives here so one transaction gives one entry
whichever way it arrived.
"""
import logging

from odoo import _, api, fields, models
from odoo.exceptions import ValidationError

_logger = logging.getLogger(__name__)


class L10nSeMyntBooking(models.AbstractModel):
    _name = 'l10n_se_mynt.booking'
    _description = 'Mynt card transaction booking'

    # ── Tax ───────────────────────────────────────────────────────────

    @api.model
    def mynt_resolve_tax(self, vat_rate, company=None):
        """Return the input VAT tax for a Mynt VAT rate, or an empty record.

        Older charts named the input VAT taxes ``I``/``I6``/``I12``; the 18.0
        Swedish chart names them by rate and goods/services (``25% G``). The
        legacy name is tried first, then rate + purchase + percent.
        """
        company = company or self.env.company
        Tax = self.env['account.tax']
        if not float(vat_rate or 0.0):
            return Tax
        legacy = {6.0: 'I6', 12.0: 'I12', 25.0: 'I'}.get(float(vat_rate))
        if legacy:
            tax = Tax.search([
                ('name', '=', legacy), ('amount', '=', float(vat_rate))],
                limit=1)
            if tax:
                return tax
        return Tax.search([
            ('company_id', '=', company.id),
            ('type_tax_use', '=', 'purchase'),
            ('amount_type', '=', 'percent'),
            ('amount', '=', float(vat_rate)),
            ('name', 'not like', 'EU'),
            ('name', 'not like', 'EX'),
        ], order='id', limit=1)

    @api.model
    def mynt_tax_ids(self, vat_rate, company=None):
        """Return a ``(6, 0, ids)`` command for the VAT rate (or ``False``).

        A rate that has no matching tax is an error — a silently dropped VAT
        row hides a cost.
        """
        rate = float(vat_rate or 0.0)
        tax = self.mynt_resolve_tax(rate, company=company)
        if rate and not tax:
            raise ValidationError(
                _("No input VAT tax found for the rate %s.", vat_rate))
        return [(6, 0, tax.ids)] if tax else [(6, 0, [])]

    # ── Accounts ──────────────────────────────────────────────────────

    @api.model
    def mynt_expense_account(self, journal, account_ref, account_id=None):
        """The expense account of a transaction.

        ``account_ref`` is the ``Account`` column of the Mynt CSV — a code;
        older files may carry the account name. Falls back to the journal's
        card credit account, like the CSV import always did.
        """
        if account_id:
            return self.env['account.account'].browse(account_id)
        Account = self.env['account.account']
        domain = [('company_ids', 'in', journal.company_id.id)]
        account = Account
        if account_ref:
            account = Account.search(
                domain + [('code', '=', account_ref)], limit=1)
            if not account:
                account = Account.search(
                    domain + [('name', '=', account_ref)], limit=1)
        return account or journal.card_credit_account

    # ── The move ──────────────────────────────────────────────────────

    @api.model
    def mynt_move_type(self, amount):
        """A purchase is an ``in_invoice``; money back is an ``in_refund``."""
        return 'in_refund' if amount > 0 else 'in_invoice'

    @api.model
    def mynt_net_amount(self, amount, vat_amount):
        """The amount without VAT.

        Mynt reports ``VAT amount`` with the same sign as ``Amount`` (both
        negative for a purchase), so the net is the difference.
        """
        return round(amount - vat_amount, 2)

    @api.model
    def mynt_partner(self, description):
        """The partner of a transaction. Mynt sends the merchant name."""
        if not description:
            return self.env['res.partner']
        Partner = self.env['res.partner']
        partner = Partner.search([('name', '=', description)], limit=1)
        if not partner:
            partner = Partner.create({
                'name': description, 'company_type': 'company'})
        return partner

    @api.model
    def mynt_reference(self, comment=''):
        """``Comment/Mynt/0001`` — the reference the CSV import always built."""
        return '%s/%s' % (
            comment or '',
            self.env['ir.sequence'].next_by_code('account.move.mynt') or '')

    @api.model
    def mynt_move_values(self, journal, transaction):
        """The ``account.move`` values for one Mynt transaction.

        ``transaction`` is a dict; the CSV importer maps a CSV row into it
        and the webhook maps a transaction payload into it.
        """
        amount = transaction.get('amount') or 0.0
        vat_amount = transaction.get('vat_amount') or 0.0
        net = self.mynt_net_amount(amount, vat_amount)
        account = self.mynt_expense_account(
            journal, transaction.get('account_ref'),
            account_id=transaction.get('account_id'))
        tax_ids = self.mynt_tax_ids(transaction.get('vat_rate'), journal.company_id)
        date = fields.Date.to_date(transaction.get('date'))
        partner = self.mynt_partner(transaction.get('description'))
        return {
            'journal_id': journal.id,
            'move_type': self.mynt_move_type(amount),
            'ref': self.mynt_reference(transaction.get('comment')),
            'invoice_origin': ' '.join(filter(None, (
                transaction.get('person') or '',
                transaction.get('card_name') or '',
                transaction.get('card_number') or '',
            ))),
            'date': date,
            'invoice_date': date,
            'checked': False,
            'partner_id': partner.id or False,
            'invoice_line_ids': [(0, 0, {
                'account_id': account.id,
                'name': ' '.join(filter(None, (
                    transaction.get('category') or '',
                    transaction.get('comment') or '',
                ))) or _("Card transaction"),
                'quantity': 1.0,
                'price_unit': abs(net),
                'tax_ids': tax_ids,
            })],
        }

    @api.model
    def mynt_create_move(self, journal, transaction):
        """Create the (unposted) move for one transaction."""
        return self.env['account.move'].create(
            self.mynt_move_values(journal, transaction))

    # ── The statement and its lines ───────────────────────────────────

    @api.model
    def mynt_statement(self, journal, date):
        """The card statement of the month, created on first use.

        ``date`` may be a date or an ISO string.
        """
        Statement = self.env['account.card.statement']
        month = fields.Date.to_date(date).replace(day=1)
        statement = Statement.search([
            ('journal_id', '=', journal.id),
            ('date', '=', month),
            ('state', '!=', 'cancelled'),
        ], limit=1)
        if not statement:
            statement = Statement.create({
                'journal_id': journal.id,
                'date': month,
                'name': _('mynt card transaction: %s') % month.strftime('%Y:%m'),
            })
        return statement

    @api.model
    def mynt_statement_line_values(self, transaction, move):
        """The ``account.card.statement.line`` values for a transaction."""
        currency = self.env['res.currency'].search(
            [('name', '=ilike', transaction.get('currency') or 'SEK')],
            limit=1)
        account = self.mynt_expense_account(
            move.journal_id, transaction.get('account_ref'))
        if transaction.get('amount', 0.0) > 0 and not account:
            account = self.env['account.account'].search([
                ('company_ids', 'in', move.company_id.id),
                ('code', '=', '6061'),
            ], limit=1)
        date = fields.Date.to_date(transaction.get('date'))
        return {
            'name': '%s %s' % (
                fields.Date.to_string(date) if date else '',
                transaction.get('description') or ''),
            'account_move_id': move.id,
            'date': date,
            'amount': transaction.get('amount') or 0.0,
            'currency': currency.id or self.env.ref('base.main_company').currency_id.id,
            'original_amount': transaction.get('original_amount') or 0.0,
            'original_currency': transaction.get('original_currency') or '',
            'vat_amount': transaction.get('vat_amount') or 0.0,
            'vat_rate': str(transaction.get('vat_rate') or ''),
            'reverse_vat': transaction.get('reverse_vat') or '',
            'description': transaction.get('description') or '',
            'account': account.id,
            'category': transaction.get('category') or '',
            'comment': transaction.get('comment') or '',
            'filename': transaction.get('filename') or '',
            'settlement_status': transaction.get('settlement_status') or '',
            'person': transaction.get('person') or '',
            'team': transaction.get('team') or '',
            'card_number': transaction.get('card_number') or '',
            'card_name': transaction.get('card_name') or '',
            'accounting_status': transaction.get('accounting_status') or '',
        }

    @api.model
    def mynt_create_statement_line(self, transaction, move, statement):
        """Attach the transaction to the month's statement.

        A ``Top up`` is a repayment: it links through
        ``repayment_account_card_statement_id`` instead of being a purchase
        on the statement.
        """
        line = self.env['account.card.statement.line'].create(
            self.mynt_statement_line_values(transaction, move))
        if transaction.get('category') != 'Top up':
            line.account_card_statement_id = statement.id
        else:
            line.repayment_account_card_statement_id = statement.id
        return line
