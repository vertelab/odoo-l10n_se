# -*- coding: utf-8 -*-
# Copyright 2026 Vertel Sverige AB (https://vertel.se)
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl.html).
import logging

from odoo import api, fields, models

_logger = logging.getLogger(__name__)


class L10nSeMyntApiCard(models.Model):
    _name = 'l10n_se_mynt_api.card'
    _description = 'Mynt Card'
    _order = 'last_four, id'

    name = fields.Char(string="Name", compute='_compute_name', store=True)
    connection_id = fields.Many2one(
        'l10n_se_mynt_api.connection', string="Connection", required=True,
        index=True, ondelete='cascade')
    company_id = fields.Many2one(
        'res.company', related='connection_id.company_id', store=True)
    card_id = fields.Char(string="Mynt Card Id", required=True, index=True)
    last_four = fields.Char(string="Last Four Digits")
    kind = fields.Selection([
        ('virtual', 'Virtual'),
        ('physical', 'Physical'),
    ], string="Kind", default='virtual')
    status = fields.Selection([
        ('OK', 'OK'),
        ('Blocked', 'Blocked'),
        ('PRE_ORDER', 'Pre-order'),
        ('Terminated', 'Terminated'),
    ], string="Status", default='OK')
    person_id = fields.Many2one(
        'res.partner', string="Cardholder",
        help="Mynt's Person is mirrored on res.partner (Q2).")

    _sql_constraints = [
        ('connection_card_uniq', 'UNIQUE(connection_id, card_id)',
         'A card is stored once per connection.'),
    ]

    @api.depends('last_four', 'card_id')
    def _compute_name(self):
        for card in self:
            card.name = card.last_four or card.card_id or ''


class L10nSeMyntApiPick(models.Model):
    """A ``card_assignment_requested`` payload, kept as information only.

    The spec is explicit: nothing is created from this webhook — the persons
    and cards are created by us through the API with the same externalId.
    """
    _name = 'l10n_se_mynt_api.pick'
    _description = 'Mynt Onboarding Card Pick'
    _order = 'id desc'

    connection_id = fields.Many2one(
        'l10n_se_mynt_api.connection', string="Connection", required=True,
        index=True, ondelete='cascade')
    event_id = fields.Many2one('l10n_se_mynt_api.event', string="Event")
    mynt_company_id = fields.Char(string="Mynt Company Id")
    payload_json = fields.Text(string="Payload", required=True)
    received_at = fields.Datetime(
        string="Received At", default=fields.Datetime.now, required=True)
    handled = fields.Boolean(string="Handled", default=False)
