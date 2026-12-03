# Copyright 2026 Vertel Sverige AB (https://vertel.se)
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl.html).

from odoo import fields, models, _


class AccountPaymentLine(models.Model):
    _inherit = "account.payment.line"

    se_end_to_end_id = fields.Char(
        string=_("End-to-End ID (SE)"),
        size=35,
        help=_("Unique identifier for this payment transaction. "
        "Shown in bank statements and reconciliation.\n"
        "Leave empty to auto-generate from the payment line ID."),
    )
