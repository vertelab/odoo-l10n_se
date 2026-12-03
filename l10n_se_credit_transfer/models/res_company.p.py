# Copyright 2026 Vertel Sverige AB (https://vertel.se)
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl.html).

from odoo import fields, models, _


class ResCompany(models.Model):
    _inherit = "res.company"

    se_initiating_party_identifier = fields.Char(
        string=_("SE Initiating Party Identifier"),
        size=35,
        help=_("Identifier sent in the InitgPty/Id/OrgId/Othr/Id element.\n"
        "For Swedbank MIG 2.0: signer ID with format nnnnnnnnnORInnnn "
        "(e.g. 012345678ORI0001) — get this from your Swedbank agreement.\n"
        "For other banks: your bankgiro number (7 digits, e.g. 993-8812), "
        "your organisation number (e.g. 556219-3051) or the customer number "
        "from your bank agreement. Separators such as '-' are removed when "
        "the file is generated, and the value must be 7-35 characters.\n"
        "This is the company default. A payment mode can override it, and "
        "the mode's value then takes priority.",
    )
    se_corporate_pay_agreement_id = fields.Char(
        string=_("SE Corporate Pay Agreement ID"),
        size=35,
        help=_("Corporate Pay Agreement ID for Dbtr/Id/OrgId/Othr/Id.\n"
        "For Swedbank MIG 2.0: format nnnnnnnnnCPOnnnn "
        "(e.g. 123456789CPO0001) — get this from your Swedbank agreement.\n"
        "This is the company default. A payment mode can override it, and "
        "the mode's value then takes priority.",
    )

