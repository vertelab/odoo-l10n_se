# -*- coding: utf-8 -*-
# Copyright 2026 Vertel Sverige AB (https://vertel.se)
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl.html).
"""White Label: Mynt's web and mobile app in our brand.

The level is chosen on the connection; this file carries the white-labelling
parameters Mynt asks for (docs.mynt.com/web-mobile, 2026-12-29): domain via
CNAME, the required assets, the colour palette, the fonts and the button
radius — plus the module selection, which is explicit and NOT verified.

Nothing here claims what Mynt owns on this level. Card ordering, the API
surface and the partner tariff are open questions (see README) and are not
assumed anywhere in the code.
"""
from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError

# Mynt's documented defaults (docs.mynt.com/web-mobile). They are what Mynt
# shows when nothing is set — not a recommendation.
COLOR_DEFAULTS = {
    'wl_color_primary': '#2A73FF',
    'wl_color_secondary': '#000000',
    'wl_color_background': '#F8F8F7',
    'wl_color_menu_background': '#F8F8F7',
    'wl_color_virtual_card': '#2A73FF',
    'wl_color_text_primary': '#1C1B1F',
    'wl_color_text_secondary': '#68676A',
}

FONT_DEFAULTS = {
    'wl_font_primary': 'Mynt Sans Display',
    'wl_font_secondary': 'Inter',
}

# The assets Mynt asks for, with the format and dimensions from their guide.
# Used for the help texts so the requirement is next to the field, and for
# the labels that say an asset is missing.
WL_ASSETS = [
    ('wl_logo', "Logo", "SVG, 130 x 40 px"),
    ('wl_favicon', "Favicon", "ICO, 32 x 32 px"),
    ('wl_login_image', "Login Page Image", "WEBP, 720 x 1024 px"),
    ('wl_overview_image', "Overview Image", "WEBP, 900 x 250 px"),
    ('wl_physical_card_image', "Physical Card Image", "SVG, 234 x 141 px"),
]


class L10nSeMyntApiConnectionWhiteLabel(models.Model):
    _inherit = 'l10n_se_mynt_api.connection'

    # ── Level flags ───────────────────────────────────────────────────
    is_white_label = fields.Boolean(
        string="Is White Label", compute='_compute_is_white_label',
        store=True,
        help="True when the level is White Label: Mynt's web and mobile app "
             "in our brand.")

    # ── Domain (CNAME) ────────────────────────────────────────────────
    wl_domain = fields.Char(
        string="Brand Domain", copy=False,
        help="Our own domain for the white-labelled app, e.g. "
             "kort.vertel.se. Point it to Mynt's target with a CNAME record.")
    wl_domain_target = fields.Char(
        string="CNAME Target", copy=False,
        help="The domain Mynt's technical contact gives us. Never guessed — "
             "it comes from Mynt.")
    wl_domain_confirmed = fields.Boolean(
        string="Confirmed with Mynt", copy=False, default=False,
        help="The configuration is confirmed with Mynt. Until then the "
             "instance is not active and no user is sent there.")
    wl_domain_confirmed_at = fields.Datetime(
        string="Confirmed At", readonly=True, copy=False)
    wl_domain_state = fields.Selection([
        ('not_set', 'Not set'),
        ('pending', 'Not confirmed'),
        ('confirmed', 'Confirmed'),
    ], string="Domain Status", compute='_compute_wl_domain_state', store=True)
    wl_cname_record = fields.Text(
        string="DNS Record", compute='_compute_wl_cname_record',
        help="The record to create in our DNS (PowerDNS). Applying it and "
             "the certificate is an infrastructure step, not done from "
             "Odoo.")

    # ── Assets ────────────────────────────────────────────────────────
    wl_logo = fields.Binary(
        string="Logo", attachment=True, copy=False,
        help="Shown in the UI. SVG preferred, 130 x 40 px.")
    wl_favicon = fields.Binary(
        string="Favicon", attachment=True, copy=False,
        help="Browser tab icon. ICO, 32 x 32 px.")
    wl_login_image = fields.Binary(
        string="Login Page Image", attachment=True, copy=False,
        help="Image on the login screen. WEBP, 720 x 1024 px.")
    wl_overview_image = fields.Binary(
        string="Overview Image", attachment=True, copy=False,
        help="Hero image in the overview section. WEBP, 900 x 250 px.")
    wl_physical_card_image = fields.Binary(
        string="Physical Card Image", attachment=True, copy=False,
        help="Appearance of the physical card in the app. SVG, 234 x 141 px.")
    wl_missing_assets = fields.Char(
        string="Missing Assets", compute='_compute_wl_missing_assets',
        help="The assets Mynt still requires before the branding is "
             "complete.")

    # ── Colours, fonts, buttons ───────────────────────────────────────
    wl_color_primary = fields.Char(
        string="Primary Color", default=COLOR_DEFAULTS['wl_color_primary'],
        help="Buttons, links, highlights and icons.")
    wl_color_secondary = fields.Char(
        string="Secondary Color",
        default=COLOR_DEFAULTS['wl_color_secondary'],
        help="Supporting accents or less prominent UI elements.")
    wl_color_background = fields.Char(
        string="Main Background",
        default=COLOR_DEFAULTS['wl_color_background'],
        help="General background of the application UI.")
    wl_color_menu_background = fields.Char(
        string="Menu Background",
        default=COLOR_DEFAULTS['wl_color_menu_background'],
        help="Optional background colour for the sidebar/menu.")
    wl_color_virtual_card = fields.Char(
        string="Virtual Card Color",
        default=COLOR_DEFAULTS['wl_color_virtual_card'],
        help="Distinguishes virtual cards from physical ones.")
    wl_color_text_primary = fields.Char(
        string="Primary Text Color",
        default=COLOR_DEFAULTS['wl_color_text_primary'],
        help="Main text for content and important UI elements.")
    wl_color_text_secondary = fields.Char(
        string="Secondary Text Color",
        default=COLOR_DEFAULTS['wl_color_text_secondary'],
        help="Hints, labels and less prominent text.")
    wl_font_primary = fields.Char(
        string="Primary Font", default=FONT_DEFAULTS['wl_font_primary'],
        help="Main headings and prominent UI labels.")
    wl_font_secondary = fields.Char(
        string="Secondary Font", default=FONT_DEFAULTS['wl_font_secondary'],
        help="General content and supporting text.")
    wl_button_radius = fields.Integer(
        string="Button Corner Radius", default=8,
        help="How rounded the button edges are, in pixels.")

    # ── Module selection (explicit and not verified) ──────────────────
    wl_modules = fields.Text(
        string="Modules", copy=False,
        help="Mynt says the partner chooses the modules, features and "
             "integrations. The catalogue is NOT documented: write the "
             "modules we want here, one per line. Nothing is enabled before "
             "it is confirmed with Mynt.")
    wl_modules_verified = fields.Boolean(
        string="Modules Verified with Mynt", copy=False, default=False,
        help="The module catalogue and the selection are confirmed with "
             "Mynt. Until then the selection never activates anything.")

    # ── Compute ───────────────────────────────────────────────────────

    @api.depends('level')
    def _compute_is_white_label(self):
        for connection in self:
            connection.is_white_label = connection.level == 'white_label'

    @api.depends('wl_domain', 'wl_domain_target', 'wl_domain_confirmed')
    def _compute_wl_domain_state(self):
        for connection in self:
            if not connection.wl_domain:
                connection.wl_domain_state = 'not_set'
            elif connection.wl_domain_confirmed:
                connection.wl_domain_state = 'confirmed'
            else:
                connection.wl_domain_state = 'pending'

    @api.depends('wl_domain', 'wl_domain_target')
    def _compute_wl_cname_record(self):
        for connection in self:
            if not connection.wl_domain or not connection.wl_domain_target:
                connection.wl_cname_record = False
                continue
            connection.wl_cname_record = '%s. CNAME %s.' % (
                connection.wl_domain, connection.wl_domain_target)

    @api.depends('wl_logo', 'wl_favicon', 'wl_login_image',
                 'wl_overview_image', 'wl_physical_card_image')
    def _compute_wl_missing_assets(self):
        for connection in self:
            missing = [label for field_name, label, _spec in WL_ASSETS
                       if not connection[field_name]]
            # The compute depends on the fields, so read them all: a binary
            # that is empty is False.
            connection.wl_missing_assets = ', '.join(missing) or False

    # ── Guards ────────────────────────────────────────────────────────

    def _wl_check_evidence(self):
        """Never claim what Mynt has not confirmed.

        A module selection without the verified flag does nothing; that is
        the whole point of W3 (the catalogue is not documented).
        """
        self.ensure_one()
        if not self.wl_modules_verified:
            raise UserError(_(
                "The module catalogue is not verified with Mynt. Nothing is "
                "enabled before the selection is confirmed — set 'Modules "
                "Verified with Mynt' when Mynt has confirmed it."))
        return True

    def action_wl_apply_modules(self):
        """Report the selection; enabling modules waits for Mynt's answer."""
        self.ensure_one()
        self._wl_check_evidence()
        if not (self.wl_modules or '').strip():
            raise ValidationError(_("No modules are written down."))
        raise UserError(_(
            "The selection is noted but cannot be applied: how a module "
            "selection is sent to Mynt is not documented yet (open question "
            "W-q5)."))
        return True

    def action_wl_confirm_domain(self):
        """Mark the domain as confirmed with Mynt (after the confirmation)."""
        self.ensure_one()
        if not self.wl_domain or not self.wl_domain_target:
            raise UserError(_(
                "Set the brand domain and the CNAME target from Mynt before "
                "confirming."))
        self.write({
            'wl_domain_confirmed': True,
            'wl_domain_confirmed_at': fields.Datetime.now(),
        })
        return True
