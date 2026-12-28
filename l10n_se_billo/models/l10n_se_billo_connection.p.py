# Copyright 2026 Vertel Sverige AB (https://vertel.se)
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl.html).

import logging

from odoo import _, api, fields, models
from odoo.exceptions import ValidationError

_logger = logging.getLogger(__name__)

SANDBOX_URL = 'https://sandbox-sender-api.billo.life'
PRODUCTION_URL = 'https://sender-api.billo.life'

SANDBOX_IDENTITY_URL = 'https://sandbox-identity.billo.life'
PRODUCTION_IDENTITY_URL = 'https://identity.billo.life'

ENVIRONMENTS = [
    ('sandbox', 'Sandbox'),
    ('production', 'Production'),
]

# Billo wants the payment method as a string: "1" is bankgiro, "2" is
# plusgiro (docs/billo-kontrakt.md, context.invoice.payment.method).
PAYMENT_METHODS = [
    ('1', 'Bankgiro'),
    ('2', 'Plusgiro'),
]

# Billo forbids `retain` for payable content. Only these types may carry
# it, and only with an agreement (docs/billo-kontrakt.md).
RETAINABLE_TYPES = (
    'letter.salary', 'letter.creditnotice',
)


class L10nSeBilloConnection(models.Model):
    _name = 'l10n_se_billo.connection'
    _description = 'Billo Connection'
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
    identity_url = fields.Char(
        string="Identity URL", compute='_compute_base_url',
        help="The OAuth2 token endpoint base for the environment.")

    # ── Credentials (restricted group) ────────────────────────────────
    client_id = fields.Char(
        string="Client ID",
        groups='l10n_se_billo.group_billo_connection_manager')
    client_secret = fields.Char(
        string="Client Secret",
        groups='l10n_se_billo.group_billo_connection_manager')
    tenant_key = fields.Char(
        string="Tenant Key",
        groups='l10n_se_billo.group_billo_connection_manager',
        help="The tenant's supplier-UUID in lower case; it goes into the "
             "URL path /v1/tenant/{tenantKey}/...")

    # ── Token cache ───────────────────────────────────────────────────
    access_token = fields.Char(string="Access Token", readonly=True, copy=False)
    token_expires_at = fields.Datetime(
        string="Token Expires At", readonly=True, copy=False)

    # ── Payment details ───────────────────────────────────────────────
    payment_method = fields.Selection(
        PAYMENT_METHODS, string="Payment Method", default='1',
        required=True,
        help="\"1\" is bankgiro and \"2\" is plusgiro in "
             "context.invoice.payment.method.")
    account = fields.Char(
        string="Account",
        help="Bankgiro or plusgiro number for context.invoice.payment.account.")

    # ── Webhook ───────────────────────────────────────────────────────
    webhook_secret = fields.Char(
        string="Webhook Secret",
        groups='l10n_se_billo.group_billo_connection_manager')
    webhook_url = fields.Char(
        string="Webhook URL", compute='_compute_webhook_url',
        help="The URL registered at Billo for this connection.")

    delivery_ids = fields.One2many(
        'l10n_se_billo.delivery', 'connection_id', string="Deliveries")
    webhook_event_ids = fields.One2many(
        'l10n_se_billo.webhook.event', 'connection_id',
        string="Webhook Events")

    _sql_constraints = [
        ('company_environment_uniq', 'UNIQUE(company_id, environment)',
         'A company can have one Billo connection per environment.'),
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
            if connection.environment == 'sandbox':
                connection.base_url = SANDBOX_URL
                connection.identity_url = SANDBOX_IDENTITY_URL
            else:
                connection.base_url = PRODUCTION_URL
                connection.identity_url = PRODUCTION_IDENTITY_URL

    def _compute_webhook_url(self):
        for connection in self:
            base = self.env['ir.config_parameter'].sudo().get_param(
                'web.base.url') or ''
            if not base or not connection.id:
                connection.webhook_url = False
            else:
                connection.webhook_url = (
                    '%s/l10n_se_billo/webhook/%s'
                    % (base.rstrip('/'), connection.id))

    @api.constrains('tenant_key')
    def _check_tenant_key(self):
        for connection in self:
            key = (connection.tenant_key or '').strip()
            # The tenant key is a UUID in lower case (supplier-UUID). Billo
            # puts it in the URL path and in the webhook referenceId.
            if key and (key != key.lower() or ' ' in key):
                raise ValidationError(_(
                    "The tenant key is the supplier-UUID in lower case."))

    # ── Token ─────────────────────────────────────────────────────────

    def _token_valid(self):
        self.ensure_one()
        return bool(self.access_token and self.token_expires_at
                    and self.token_expires_at > fields.Datetime.now())

    def _token_expired(self):
        self.ensure_one()
        return not self._token_valid()

    # ── Webhook lifecycle (task 6.3) ──────────────────────────────────

    def action_billo_sync_webhook(self):
        """List the webhook subscriptions and (re)register ours.

        Billo's `GET /v1/webhook` omits the secrets, so the stored secret is
        filled in from the connection before the full list is PUT back.
        The first subscription is set up by Billo support; a PUT without an
        existing configuration answers 404 (design D8).
        """
        self.ensure_one()
        return self.env['l10n_se_billo.client'].sync_webhook(self)
