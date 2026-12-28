# -*- coding: utf-8 -*-
# Copyright (C) 2026 Vertel Sverige AB
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

from odoo import api, fields, models


ROT = 'rot'
RUT = 'rut'
GRON_TEKNIK = 'gron_teknik'

TYPES = [
    (ROT, 'ROT'),
    (RUT, 'RUT'),
    (GRON_TEKNIK, 'Green technology'),
]

#: The request type sent to Skatteverket for each code type.
REQUEST_TYPE = {
    ROT: 'ROT',
    RUT: 'RUT',
    GRON_TEKNIK: 'GRON_TEKNIK',
}

#: Percentage of the work cost that may be deducted, per type, when the
#: company has not set its own value (Villkor för rot- och rutavdrag 2026.14).
DEFAULT_PERCENT = {
    ROT: 30.0,
    RUT: 50.0,
    GRON_TEKNIK: 0.0,
}


class L10nSeRotrutCode(models.Model):
    """A work code from Skatteverket's schema 1.1.

    The codes are data (``noupdate="1"``) but the model is editable so a
    new code can be added when Skatteverket adds one — the codes in the
    schema are documentation, not a restriction the XSD enforces.
    """

    _name = 'l10n_se.rotrut.code'
    _description = 'ROT/RUT work code'
    _order = 'type, skv_code'

    name = fields.Char(required=True, translate=True)
    skv_code = fields.Char(
        required=True, string='Code',
        help="The value sent as TypAvUtfortArbete, e.g. BYGG or STADNING.")
    type = fields.Selection(
        TYPES, required=True, default=ROT,
        help="ROT (construction), RUT (household services) or GRON_TEKNIK "
             "(green technology).")
    default_percent = fields.Float(
        string='Default percent', digits=(5, 2),
        help="Share of the work cost that may be deducted with this code. "
             "Normally 30 for ROT and 50 for RUT.")
    request_type = fields.Selection(
        [('ROT', 'ROT'), ('RUT', 'RUT'), ('GRON_TEKNIK', 'GRON_TEKNIK')],
        string='Request type', compute='_compute_request_type',
        help="The TypAvBegaran the code is sent under.")

    _sql_constraints = [
        ('skv_code_uniq', 'unique(skv_code)', 'The work code must be unique.'),
    ]

    def _compute_request_type(self):
        for code in self:
            code.request_type = REQUEST_TYPE.get(code.type)
