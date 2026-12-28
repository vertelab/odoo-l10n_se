# -*- coding: utf-8 -*-
# Copyright (C) 2026 Vertel Sverige AB
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

from odoo import fields, models


class ResCompany(models.Model):
    _inherit = 'res.company'

    rotrut_rot_percent = fields.Float(
        string='ROT percent', default=30.0, digits=(5, 2),
        help="Share of the work cost that may be deducted for ROT work "
             "(Villkor för rot- och rutavdrag 2026.14: 30 %).")
    rotrut_rut_percent = fields.Float(
        string='RUT percent', default=50.0, digits=(5, 2),
        help="Share of the work cost that may be deducted for RUT work "
             "(Villkor för rot- och rutavdrag 2026.14: 50 %).")
    rotrut_orgnr = fields.Char(
        string='ROT/RUT organisation number',
        size=12,
        help="The executor's organisation number (10 or 12 digits) sent as "
             "Utforare in the payout request. Defaults to the company's "
             "registry number.")
