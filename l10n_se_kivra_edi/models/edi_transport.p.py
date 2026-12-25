# -*- coding: utf-8 -*-
# Copyright 2026 Vertel Sverige AB (https://vertel.se)
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl.html).

from odoo import fields, models


class EdiTransport(models.Model):
    _inherit = 'edi.transport'

    transport_type = fields.Selection(
        selection_add=[('kivra', 'Kivra')],
        ondelete={'kivra': 'set default'})
