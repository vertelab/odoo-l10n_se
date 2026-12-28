# -*- coding: utf-8 -*-
# Copyright 2026 Vertel Sverige AB (https://vertel.se)
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl.html).
from odoo import fields, models


class ResCompany(models.Model):
    _inherit = 'res.company'

    mynt_connection_ids = fields.One2many(
        'l10n_se_mynt_api.connection', 'company_id', string="Mynt Connections")
    mynt_company_id = fields.Char(
        string="Mynt Company Id", readonly=True, copy=False,
        help="Mynt's id for this company. Written when the company is "
             "registered at Mynt; never typed.")
    mynt_external_id = fields.Char(
        string="Mynt External Id", readonly=True, copy=False,
        help="Our externalId for the company. Set once before the first call "
             "and reused on every retry.")


class ResPartner(models.Model):
    _inherit = 'res.partner'

    mynt_person_id = fields.Char(
        string="Mynt Person Id", readonly=True, copy=False, index=True)
    mynt_external_id = fields.Char(
        string="Mynt External Id", readonly=True, copy=False,
        help="Our externalId for this person; set once before the first "
             "call and reused on every retry.")
    mynt_role = fields.Selection([
        ('ADMIN', 'Admin'),
        ('CARD_HOLDER', 'Card Holder'),
        ('ACCOUNTANT', 'Accountant'),
        ('NONE', 'None'),
    ], string="Mynt Role", help="The role Mynt sees for this person.")
    mynt_invited_at = fields.Datetime(
        string="Invited At", readonly=True, copy=False,
        help="When the invitation e-mail was sent (re-invitation updates it).")
    mynt_connection_ids = fields.Many2many(
        'l10n_se_mynt_api.connection', string="Mynt Connections")
