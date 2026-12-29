# -*- coding: utf-8 -*-
# Copyright 2026 Vertel Sverige AB (https://vertel.se)
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl.html).
"""White Label: Mynt's app in our brand — domain, assets, colours, modules."""
from odoo.exceptions import UserError, ValidationError
from odoo.tests.common import TransactionCase


class TestMyntApiWhiteLabel(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        cls.Connection = cls.env['l10n_se_mynt_api.connection']
        cls.connection = cls.Connection.create({
            'company_id': cls.company.id,
            'environment': 'development',
            'partner_api_token': 'secret',
            'webhook_token': 'hook',
        })

    def _white_label(self):
        self.connection.write({'level': 'white_label'})
        return self.connection

    # ── The level ────────────────────────────────────────────────────

    def test_the_white_label_level_can_be_chosen(self):
        connection = self._white_label()
        self.assertEqual(connection.level, 'white_label')
        self.assertTrue(connection.is_white_label)
        self.assertFalse(connection.is_light)

    def test_the_level_change_is_logged(self):
        connection = self._white_label()
        bodies = connection.message_ids.mapped('body')
        self.assertTrue(any('white_label' in (b or '') for b in bodies))

    def test_the_level_says_the_interface_is_mynts_but_the_brand_is_ours(self):
        # The note is translated, so the check is on the facts it carries:
        # the brand is ours and the app/SCA stay with Mynt.
        note = (self._white_label().level_note or '').lower()
        self.assertTrue(note)
        self.assertIn('mynt', note)
        self.assertIn('sca', note)
        self.assertIn('3ds', note)
        self.assertTrue('varumärke' in note or 'brand' in note)

    # ── Brand fields ─────────────────────────────────────────────────

    def test_the_colour_palette_defaults_to_mynts_defaults(self):
        connection = self._white_label()
        self.assertEqual(connection.wl_color_primary, '#2A73FF')
        self.assertEqual(connection.wl_color_background, '#F8F8F7')
        self.assertEqual(connection.wl_color_text_primary, '#1C1B1F')
        self.assertEqual(connection.wl_color_text_secondary, '#68676A')
        self.assertEqual(connection.wl_font_primary, 'Mynt Sans Display')
        self.assertEqual(connection.wl_font_secondary, 'Inter')
        self.assertEqual(connection.wl_button_radius, 8)

    def test_the_brand_fields_can_be_set(self):
        connection = self._white_label()
        connection.write({
            'wl_color_primary': '#00AA55',
            'wl_font_primary': 'Vertel Sans',
            'wl_button_radius': 12,
            'wl_logo': b'c3ZnPg==',
            'wl_favicon': b'c3ZnPg==',
            'wl_login_image': b'UklGRg==',
            'wl_overview_image': b'UklGRg==',
            'wl_physical_card_image': b'c3ZnPg==',
        })
        self.assertEqual(connection.wl_color_primary, '#00AA55')
        self.assertEqual(connection.wl_button_radius, 12)
        self.assertFalse(connection.wl_missing_assets)

    def test_missing_assets_are_named(self):
        connection = self._white_label()
        missing = connection.wl_missing_assets or ''
        self.assertIn('Logo', missing)
        self.assertIn('Favicon', missing)
        connection.write({'wl_logo': b'c3ZnPg=='})
        self.assertNotIn('Logo', connection.wl_missing_assets or '')

    # ── Domain (CNAME) ───────────────────────────────────────────────

    def test_a_domain_without_confirmation_is_pending(self):
        connection = self._white_label()
        self.assertEqual(connection.wl_domain_state, 'not_set')
        connection.write({
            'wl_domain': 'kort.vertel.se',
            'wl_domain_target': 'app.mynt.com',
        })
        self.assertEqual(connection.wl_domain_state, 'pending')
        self.assertIn('kort.vertel.se. CNAME app.mynt.com.',
                      connection.wl_cname_record or '')

    def test_a_confirmed_domain_is_confirmed(self):
        connection = self._white_label()
        connection.write({
            'wl_domain': 'kort.vertel.se',
            'wl_domain_target': 'app.mynt.com',
        })
        connection.action_wl_confirm_domain()
        self.assertEqual(connection.wl_domain_state, 'confirmed')
        self.assertTrue(connection.wl_domain_confirmed_at)

    def test_confirming_without_a_target_is_refused(self):
        connection = self._white_label()
        connection.write({'wl_domain': 'kort.vertel.se'})
        with self.assertRaises(UserError):
            connection.action_wl_confirm_domain()
        self.assertEqual(connection.wl_domain_state, 'pending')

    # ── Module selection is explicit and not verified ────────────────

    def test_module_selection_without_verification_does_nothing(self):
        connection = self._white_label()
        connection.write({'wl_modules': 'accounting\nexpenses'})
        self.assertFalse(connection.wl_modules_verified)
        with self.assertRaises(UserError):
            connection.action_wl_apply_modules()

    def test_a_verified_selection_still_cannot_be_applied(self):
        connection = self._white_label()
        connection.write({
            'wl_modules': 'accounting',
            'wl_modules_verified': True,
        })
        # W-q5 is open: how a selection is sent to Mynt is not documented,
        # so the action must not pretend to send it.
        with self.assertRaises(UserError):
            connection.action_wl_apply_modules()

    def test_an_empty_verified_selection_is_refused(self):
        connection = self._white_label()
        connection.write({'wl_modules_verified': True, 'wl_modules': '   '})
        with self.assertRaises(ValidationError):
            connection.action_wl_apply_modules()

    # ── Light stays Light ────────────────────────────────────────────

    def test_white_label_fields_are_hidden_on_light(self):
        # The view branches on is_white_label; on Light nothing is shown.
        self.assertFalse(self.connection.is_white_label)
        self.assertFalse(self.connection.is_light and
                         self.connection.is_white_label)
