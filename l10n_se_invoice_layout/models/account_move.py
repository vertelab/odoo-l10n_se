# -*- coding: utf-8 -*-
# Copyright 2026 Vertel Sverige AB (https://vertel.se)
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl.html).

from odoo import api, fields, models


class AccountMove(models.Model):
    _inherit = "account.move"

    se_bankgiro_number = fields.Char(
        string="Bankgiro",
        compute="_compute_se_bankgiro_number",
        help="Bankgiro number printed on the invoice. Taken from the journal "
             "of the invoice, falling back to the company's first bankgiro "
             "account. Requires l10n_se_credit_transfer for the journal "
             "field; without it the company bank account is used as-is.",
    )

    @api.depends("journal_id", "company_id")
    def _compute_se_bankgiro_number(self):
        for move in self:
            move.se_bankgiro_number = move._se_get_bankgiro_number()

    def _se_get_bankgiro_number(self):
        """Return the bankgiro number to print on this invoice, or False.

        Resolution order:
          1. The invoice journal's dedicated bankgiro account
             (``bankgiro_account_id``, provided by l10n_se_credit_transfer).
          2. Any other bank account of the company whose ``acc_type`` is
             ``bgnr``.
          3. Nothing — the footer line is then simply omitted, so an invoice
             never shows an empty "Bankgiro:" label.
        """
        self.ensure_one()
        # 1. Journal level. The field only exists when l10n_se_credit_transfer
        #    is installed; hasattr keeps this module installable on its own.
        journal = self.journal_id
        if journal and hasattr(journal, "bankgiro_account_id"):
            bgnr_account = journal.bankgiro_account_id
            if bgnr_account and bgnr_account.acc_number:
                return bgnr_account.acc_number
        # 2. Company level: first account that the Swedish module classifies
        #    as a bankgiro (acc_type == 'bgnr').
        company = self.company_id or self.env.company
        for bank in company.partner_id.bank_ids:
            if bank.acc_type == "bgnr" and bank.acc_number:
                return bank.acc_number
        return False
