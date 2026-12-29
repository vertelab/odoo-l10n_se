# -*- coding: utf-8 -*-
# Copyright 2026 Vertel Sverige AB (https://vertel.se)
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl.html).
import logging
import uuid

from odoo import api, fields, models, _
from odoo.exceptions import UserError, ValidationError

_logger = logging.getLogger(__name__)

DEVELOPMENT_URL = 'https://partner-api.dev.mynt.se'
PRODUCTION_URL = 'https://partner-api.mynt.se'
# Q1 is open: the onboarding call is documented on api.mynt.com while the API
# root is partner-api.mynt.se. Kept as its own field so the value can change
# without a code change (docs/mynt-kontrakt.md).
DEVELOPMENT_ONBOARDING_URL = 'https://api.mynt.dev.com'
PRODUCTION_ONBOARDING_URL = 'https://api.mynt.com'

# Where the cardholder logs in to Mynt (Light) — docs/mynt-kontrakt.md.
DEVELOPMENT_APP_URL = 'https://app.dev.mynt.com'
PRODUCTION_APP_URL = 'https://app.mynt.com'

# Light prices (D11/L5): the END CUSTOMER's published list price. The
# partner's price for the API is not published and is never derived from it.
# The strings are _()-wrapped where they are used so the export picks them up.
LIGHT_PRICE_SOURCE = 'https://mynt.com/foretagskort/priser'
LIGHT_PRICE_FETCHED = '2026-12-23'

# What the level owns, in plain words. Light is the level where Mynt owns the
# interface — said as a responsibility, not as a missing feature.
#
# The strings are looked up through a dict when the field is computed, so the
# translation export cannot see them. They live here as literals wrapped in
# _() in _compute_level_note instead — the keys are the level codes.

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

# The module that defines what each level may do. White Label is NOT
# listed: its behaviour lives in this module (l10n_se_mynt_api_white_label),
# so there is no separate module to wait for. Native still has its own change
# because it carries the SCA/3DS work (D9).
LEVEL_MODULES = {
    'native': 'l10n_se_mynt_api_native',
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
    is_light = fields.Boolean(
        string="Is Light", compute='_compute_is_light', store=True,
        help="True when the level is Light: Mynt owns the interface.")
    level_note = fields.Text(
        string="What the Level Owns", compute='_compute_level_note',
        help="The responsibility split of the selected level, in plain "
             "words.")
    mynt_app_url = fields.Char(
        string="Mynt Web App", compute='_compute_mynt_app_url',
        help="Where the cardholder logs in to Mynt. On Light the cards are "
             "ordered and activated there — we never order a card.")
    light_price_note = fields.Text(
        string="Light Prices", compute='_compute_light_price_note',
        help="Mynt's published list price — the end customer's price, with "
             "source and date. Not our cost.")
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

    @api.depends('environment')
    def _compute_mynt_app_url(self):
        for connection in self:
            if connection.environment == 'production':
                connection.mynt_app_url = PRODUCTION_APP_URL
            else:
                connection.mynt_app_url = DEVELOPMENT_APP_URL

    @api.depends('level')
    def _compute_is_light(self):
        for connection in self:
            connection.is_light = connection.level == 'light'

    @api.depends('level')
    def _compute_level_note(self):
        for connection in self:
            if connection.level == 'light':
                connection.level_note = _(
                    "Mynt owns the interface: the cardholder logs in to "
                    "Mynt's web and app, and Mynt handles login, SCA, 3DS, "
                    "PIN and tokenisation. Cards are ordered and activated "
                    "there. We create the company and its persons through "
                    "the API, send the e-mail invitation, receive the "
                    "transactions on the webhook and book them.")
            elif connection.level == 'native':
                connection.level_note = _(
                    "We own the interface: cards are ordered and activated "
                    "by us, and we carry SCA, 3DS and tokenisation.")
            elif connection.level == 'white_label':
                connection.level_note = _(
                    "Mynt's web and mobile app in our brand, on our domain "
                    "— Mynt still owns the app, the login, SCA and 3DS. "
                    "Nothing of our own is built.")
            else:
                connection.level_note = False

    @api.depends('level')
    def _compute_light_price_note(self):
        for connection in self:
            if connection.level != 'light':
                connection.light_price_note = False
                continue
            lines = [_("End customer's list price — not our cost; the "
                       "partner price for the API is not published.")]
            lines.append('- Essential: %s' % _("0 kr/month (up to 5 users)"))
            lines.append('- Premium: %s' % _("49 kr/month per user"))
            lines.append('- Enterprise: %s' % _("Custom"))
            lines.append(_("Source: %(src)s, fetched %(date)s",
                           src=LIGHT_PRICE_SOURCE,
                           date=LIGHT_PRICE_FETCHED))
            connection.light_price_note = '\n'.join(lines)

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

    # ── The Light gate (L1, task 2.5) ─────────────────────────────────

    @api.model
    def _mynt_native_feature_label(self, feature):
        labels = {
            'order_card': _("ordering a card"),
            'activate_card': _("activating a card"),
            'card_data': _("showing sensitive card data (PAN/CVV/PIN)"),
        }
        return labels.get(feature, feature)

    def _mynt_check_native_level(self, feature):
        """Refuse a native-only feature on Light before any network call.

        Said as a responsibility ("cards are handled in Mynt's web and "
        "app"), never as a missing feature.
        """
        self.ensure_one()
        if self.level == 'light':
            raise UserError(_(
                "On the Light level this is handled in Mynt's web and app, "
                "not through the API: %(feature)s (%(url)s). Log in there to "
                "handle the card.",
                feature=self._mynt_native_feature_label(feature),
                url=self.mynt_app_url or PRODUCTION_APP_URL))
        return True

    def action_mynt_order_card(self):
        self.ensure_one()
        self._mynt_check_native_level('order_card')
        raise UserError(_(
            "Card ordering above Light is implemented by "
            "l10n_se_mynt_api_native."))

    def action_mynt_activate_card(self):
        self.ensure_one()
        self._mynt_check_native_level('activate_card')
        raise UserError(_(
            "Card activation above Light is implemented by "
            "l10n_se_mynt_api_native."))

    def action_mynt_reveal_card_data(self):
        self.ensure_one()
        self._mynt_check_native_level('card_data')
        raise UserError(_(
            "Sensitive card data above Light is implemented by "
            "l10n_se_mynt_api_native."))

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
