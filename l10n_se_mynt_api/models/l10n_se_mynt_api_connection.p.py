# -*- coding: utf-8 -*-
# Copyright 2026 Vertel Sverige AB (https://vertel.se)
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl.html).
import logging
import uuid

from odoo import api, fields, models, _
from odoo.exceptions import ValidationError

_logger = logging.getLogger(__name__)

DEVELOPMENT_URL = 'https://partner-api.dev.mynt.se'
PRODUCTION_URL = 'https://partner-api.mynt.se'
# Q1 is open: the onboarding call is documented on api.mynt.com while the API
# root is partner-api.mynt.se. Kept as its own field so the value can change
# without a code change (docs/mynt-kontrakt.md).
DEVELOPMENT_ONBOARDING_URL = 'https://api.mynt.dev.com'
PRODUCTION_ONBOARDING_URL = 'https://api.mynt.com'

ENVIRONMENTS = [
    ('development', 'Development'),
    ('production', 'Production'),
]

# The level is a field here; what a level may do is defined in the level's own
# change (D1b/D9). Selecting a level whose change is not installed is refused.
LEVELS = [
    ('light', 'Light'),
    ('native', 'Native'),
    ('white_label', 'White Label'),
]

# The module that defines what each level may do.
LEVEL_MODULES = {
    'native': 'l10n_se_mynt_api_native',
    'white_label': 'l10n_se_mynt_api_white_label',
}


class L10nSeMyntApiConnection(models.Model):
    _name = 'l10n_se_mynt_api.connection'
    _inherit = ['mail.thread']
    _description = 'Mynt Partner API Connection'
    _order = 'company_id, environment, id'

    name = fields.Char(
        string="Name", compute='_compute_name', store=True)
    company_id = fields.Many2one(
        'res.company', string="Company", required=True, index=True,
        default=lambda self: self.env.company, ondelete='cascade')
    environment = fields.Selection(
        ENVIRONMENTS, string="Environment", required=True,
        default='development', index=True,
        help="Development and production have separate URLs, separate tokens "
             "and separate IP allowlists — they are two connections.")
    level = fields.Selection(
        LEVELS, string="Integration Level", required=True, default='light',
        index=True, tracking=True,
        help="Light (Mynt owns the interface), Native (we build it) or "
             "White Label (Mynt's app in our brand). What a level may do is "
             "defined in the level's own module.")
    active = fields.Boolean(
        default=True,
        help="Only an active connection makes calls to Mynt.")
    base_url = fields.Char(
        string="Base URL", compute='_compute_base_url',
        help="Set by the environment; never typed.")
    onboarding_base_url = fields.Char(
        string="Onboarding Base URL", compute='_compute_base_url',
        help="Q1: the host for generate-onboarding-url differs from the API "
             "root in Mynt's documentation.")

    # ── Credentials (restricted group) ────────────────────────────────
    partner_api_token = fields.Char(
        string="Partner API Token",
        groups='l10n_se_mynt_api.group_mynt_api_manager')

    # ── Booking ───────────────────────────────────────────────────────
    expense_account_id = fields.Many2one(
        'account.account', string="Expense Account",
        domain="[('company_ids', 'in', company_id)]",
        help="The account a card purchase is booked on. The webhook carries "
             "no account (the CSV has an Account column), so the connection "
             "names the default one. Without it a transaction cannot be "
             "booked.")
    journal_id = fields.Many2one(
        'account.journal', string="Card Journal",
        domain="[('company_id', '=', company_id), ('type', '=', 'card')]",
        help="The card journal purchases are booked on.")

    # ── Webhook ───────────────────────────────────────────────────────
    webhook_slug = fields.Char(
        string="Webhook Slug", copy=False, readonly=True,
        help="The path segment Mynt posts to: "
             "/l10n_se_mynt_api/webhook/<slug>. A random slug is generated "
             "when the connection is created.")
    webhook_token = fields.Char(
        string="Webhook Token",
        groups='l10n_se_mynt_api.group_mynt_api_manager',
        help="Mynt sends this in the partner-api-token header.")
    webhook_url = fields.Char(
        string="Webhook URL", compute='_compute_webhook_url',
        help="The URL to give Mynt at integration time.")

    # ── Onboarding ────────────────────────────────────────────────────
    last_onboarding_url = fields.Char(
        string="Last Onboarding URL", readonly=True, copy=False)
    last_onboarding_at = fields.Datetime(
        string="Last Onboarding At", readonly=True, copy=False)

    # ── Mynt's ids for us ─────────────────────────────────────────────
    mynt_company_id = fields.Char(
        string="Mynt Company Id", readonly=True, copy=False)
    kyc_status = fields.Selection([
        ('NOT_STARTED', 'Not started'),
        ('PENDING', 'Pending'),
        ('APPROVED', 'Approved'),
        ('REJECTED', 'Rejected'),
    ], string="KYC Status", readonly=True, copy=False,
        help="Comes from Mynt only; it can never be set locally.")
    credit_status = fields.Selection([
        ('ENABLED', 'Enabled'),
        ('DISABLED', 'Disabled'),
    ], string="Credit Status", readonly=True, copy=False)
    deposit_info = fields.Char(
        string="Deposit Info", readonly=True, copy=False,
        help="Mynt's getDepositInfo answer, kept raw. Empty until KYC is "
             "approved — no top-up details are shown before that.")
    deposit_available = fields.Boolean(
        string="Deposit Available", compute='_compute_deposit_available')

    # ── Pending onboarding picks ──────────────────────────────────────
    pending_pick_ids = fields.One2many(
        'l10n_se_mynt_api.pick', 'connection_id',
        string="Pending Card Picks",
        help="card_assignment_requested payloads. Nothing is created from "
             "them automatically — persons and cards are created by us via "
             "the API (spec).")

    transaction_ids = fields.One2many(
        'l10n_se_mynt_api.transaction', 'connection_id', string="Transactions")
    event_ids = fields.One2many(
        'l10n_se_mynt_api.event', 'connection_id', string="Events")

    _sql_constraints = [
        ('company_environment_uniq', 'UNIQUE(company_id, environment)',
         'A company can have one Mynt connection per environment.'),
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
            if connection.environment == 'production':
                connection.base_url = PRODUCTION_URL
                connection.onboarding_base_url = PRODUCTION_ONBOARDING_URL
            else:
                connection.base_url = DEVELOPMENT_URL
                connection.onboarding_base_url = DEVELOPMENT_ONBOARDING_URL

    def _compute_webhook_url(self):
        base = self.env['ir.config_parameter'].sudo().get_param(
            'web.base.url') or ''
        for connection in self:
            if not base or not connection.webhook_slug:
                connection.webhook_url = False
            else:
                connection.webhook_url = '%s/l10n_se_mynt_api/webhook/%s' % (
                    base.rstrip('/'), connection.webhook_slug)

    @api.depends('deposit_info')
    def _compute_deposit_available(self):
        for connection in self:
            connection.deposit_available = bool(connection.deposit_info)

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            vals.setdefault('webhook_slug', self._new_webhook_slug())
        return super().create(vals_list)

    @api.model
    def _new_webhook_slug(self):
        return uuid.uuid4().hex[:20]

    def write(self, vals):
        if 'level' in vals:
            self._mynt_check_level_installed(vals['level'])
            for connection in self:
                if connection.level != vals['level']:
                    _logger.info(
                        "Mynt connection %s: level %s -> %s by %s",
                        connection.id, connection.level, vals['level'],
                        self.env.user.login)
                    connection.message_post(
                        body=_("Integration level changed from %(old)s to "
                               "%(new)s.",
                               old=connection.level, new=vals['level']))
        return super().write(vals)

    @api.model
    def _mynt_check_level_installed(self, level):
        """Refuse a level whose own change is not installed (D9)."""
        module_name = LEVEL_MODULES.get(level)
        if not module_name:
            return
        module = self.env['ir.module.module'].sudo().search(
            [('name', '=', module_name)], limit=1)
        if not module or module.state != 'installed':
            raise ValidationError(_(
                "The level %(level)s needs the module %(module)s. Install it "
                "before choosing that level.",
                level=level, module=module_name))
