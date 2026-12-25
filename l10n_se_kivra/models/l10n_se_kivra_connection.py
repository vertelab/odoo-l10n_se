# -*- coding: utf-8 -*-
# Copyright 2026 Vertel Sverige AB (https://vertel.se)
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl.html).

import datetime
import logging

from odoo import api, fields, models, _
from odoo.exceptions import ValidationError

_logger = logging.getLogger(__name__)

SANDBOX_URL = 'https://sender.sandbox-api.kivra.com'
PRODUCTION_URL = 'https://sender.api.kivra.com'

ENVIRONMENTS = [
    ('sandbox', 'Sandbox'),
    ('production', 'Production'),
]

# Kivra wants the account type as a string; both the digit and the word work.
PAYMENT_METHODS = [
    ('bankgiro', 'Bankgiro'),
    ('plusgiro', 'Plusgiro'),
]

# Kivra answers 422 if `retain` is used on a content type that cannot be
# retained. Only these types may carry it (docs/kivra-kontrakt.md).
RETAINABLE_TYPES = (
    'letter.creditnotice', 'letter.salary', 'letter.signed', 'salaryslip',
    'invite.sign',
)


class L10nSeKivraConnection(models.Model):
    _name = 'l10n_se_kivra.connection'
    _description = 'Kivra Connection'
    _order = 'company_id, environment, id'

    name = fields.Char(
        string="Name", compute='_compute_name', store=True)
    company_id = fields.Many2one(
        'res.company', string="Company", required=True, index=True,
        default=lambda self: self.env.company, ondelete='cascade')
    environment = fields.Selection(
        ENVIRONMENTS, string="Environment", required=True,
        default='sandbox', index=True,
        help="Sandbox and production have completely separate credentials, "
             "tenants and recipients — they are two connections.")
    active = fields.Boolean(
        default=True,
        help="Only an active connection makes the sending method applicable.")
    base_url = fields.Char(
        string="Base URL", compute='_compute_base_url',
        help="Set by the environment; never typed.")

    # ── Credentials (restricted group) ────────────────────────────────
    client_id = fields.Char(
        string="Client ID",
        groups='l10n_se_kivra.group_kivra_connection_manager')
    client_secret = fields.Char(
        string="Client Secret",
        groups='l10n_se_kivra.group_kivra_connection_manager')
    tenant_key = fields.Char(
        string="Tenant Key",
        groups='l10n_se_kivra.group_kivra_connection_manager',
        help="Hexadecimal tenant key; it goes into the URL path "
             "/v2/tenant/{tenantKey}/...")

    # ── Token cache ───────────────────────────────────────────────────
    access_token = fields.Char(string="Access Token", readonly=True, copy=False)
    token_expires_at = fields.Datetime(
        string="Token Expires At", readonly=True, copy=False)

    # ── Payment details ───────────────────────────────────────────────
    payment_method = fields.Selection(
        PAYMENT_METHODS, string="Payment Method", default='bankgiro',
        required=True,
        help="The account type Kivra puts in payment_multiple_options.")
    account = fields.Char(
        string="Account",
        help="Bankgiro or plusgiro number for payment_multiple_options.")
    swish_alias = fields.Char(string="Swish Alias")
    swish_enabled = fields.Boolean(
        string="Swish Enabled", default=True,
        help="When off, swish_alias is sent as 'disable'.")

    # ── Webhook ───────────────────────────────────────────────────────
    webhook_secret = fields.Char(
        string="Webhook Secret",
        groups='l10n_se_kivra.group_kivra_connection_manager')
    webhook_definition_id = fields.Char(
        string="Webhook Definition ID",
        groups='l10n_se_kivra.group_kivra_connection_manager')
    webhook_url = fields.Char(
        string="Webhook URL", compute='_compute_webhook_url',
        help="The URL registered at Kivra for this connection.")
    webhook_cid_filter = fields.Char(string="Webhook Client ID Filter")
    webhook_tkey_filter = fields.Char(string="Webhook Tenant Key Filter")

    delivery_ids = fields.One2many(
        'l10n_se_kivra.delivery', 'connection_id', string="Deliveries")
    webhook_event_ids = fields.One2many(
        'l10n_se_kivra.webhook.event', 'connection_id',
        string="Webhook Events")

    _sql_constraints = [
        ('company_environment_uniq', 'UNIQUE(company_id, environment)',
         'A company can have one Kivra connection per environment.'),
    ]

    @api.depends('company_id', 'environment')
    def _compute_name(self):
        for connection in self:
            connection.name = '%s (%s)' % (
                connection.company_id.name or '',
                dict(ENVIRONMENTS).get(connection.environment, ''))

    @api.depends('environment')
    def _compute_base_url(self):
        for connection in self:
            connection.base_url = (
                SANDBOX_URL if connection.environment == 'sandbox'
                else PRODUCTION_URL)

    def _compute_webhook_url(self):
        for connection in self:
            base = self.env['ir.config_parameter'].sudo().get_param(
                'web.base.url') or ''
            if not base or not connection.id:
                connection.webhook_url = False
            else:
                connection.webhook_url = (
                    '%s/l10n_se_kivra/webhook/%s'
                    % (base.rstrip('/'), connection.id))

    @api.constrains('tenant_key')
    def _check_tenant_key(self):
        for connection in self:
            key = (connection.tenant_key or '').strip()
            if key and not all(c in '0123456789abcdefABCDEF' for c in key):
                raise ValidationError(
                    _("The tenant key is hexadecimal."))

    # ── Token ─────────────────────────────────────────────────────────

    def _token_valid(self):
        self.ensure_one()
        return bool(self.access_token and self.token_expires_at
                    and self.token_expires_at > fields.Datetime.now())

    def _token_expired(self):
        self.ensure_one()
        return not self._token_valid()

    # ── Webhook lifecycle (task 7.3) ──────────────────────────────────

    def action_kivra_register_webhook(self):
        """Register the payment webhook at Kivra and keep the secret."""
        self.ensure_one()
        client = self.env['l10n_se_kivra.client']
        definition = client.create_webhook(
            self, self.webhook_url, cid_filter=self.webhook_cid_filter or None,
            tkey_filter=self.webhook_tkey_filter or None)
        self.write({
            'webhook_definition_id': definition.get('id') or False,
            'webhook_secret': definition.get('secret') or self.webhook_secret,
        })
        return True

    def action_kivra_test_webhook(self):
        """Ask Kivra for a test delivery of the definition."""
        self.ensure_one()
        client = self.env['l10n_se_kivra.client']
        if not self.webhook_definition_id:
            raise ValidationError(
                _("Register the webhook definition first."))
        return client.test_webhook(self, self.webhook_definition_id)

    def action_kivra_delete_webhook(self):
        """Remove the webhook definition at Kivra."""
        self.ensure_one()
        client = self.env['l10n_se_kivra.client']
        if self.webhook_definition_id:
            client.delete_webhook(self, self.webhook_definition_id)
        self.write({
            'webhook_definition_id': False,
            'webhook_secret': False,
        })
        return True
