# Copyright 2026 Vertel Sverige AB (https://vertel.se)
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl.html).

from odoo.tests import tagged, TransactionCase

from ..hooks import (
    ASSET_TEMPLATES,
    MARKER_PREFIX,
    _create_asset_templates,
    _l10n_se_account,
)


@tagged('post_install', '-at_install')
class TestAssetTemplates(TransactionCase):
    """The Swedish depreciation profiles are created, safe and idempotent."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env = cls.env(context=dict(cls.env.context, tracking_disable=True))
        cls.company = cls.env.ref('base.main_company')
        cls.Profile = cls.env['account.asset.profile']

    def _profiles(self, name):
        return self.Profile.search([
            ('name', '=', name),
            ('company_id', '=', self.company.id),
        ])

    def _clear_markers(self):
        """Forget that the templates were ever created (simulate init)."""
        params = self.env['ir.config_parameter'].sudo().search([
            ('key', 'like', MARKER_PREFIX),
        ])
        params.unlink()

    # ── the templates exist ────────────────────────────────────────────

    def test_01_templates_created(self):
        """All five templates exist after install."""
        for (name, _asset, _accum, _expense, years) in ASSET_TEMPLATES:
            profiles = self._profiles(name)
            self.assertEqual(
                len(profiles), 1,
                'Expected exactly one profile named %r' % name)
            self.assertEqual(profiles.method_number, years)

    def test_02_datorer_points_at_its_accounts(self):
        """Datorer uses 1250 / 1259 / 7835 and a 3-year life."""
        datorer = self._profiles('Datorer')
        self.assertEqual(datorer.method_number, 3)
        self.assertEqual(datorer.account_asset_id.code, '1250')
        self.assertEqual(datorer.account_depreciation_id.code, '1259')
        self.assertEqual(
            datorer.account_expense_depreciation_id.code, '7835')

    def test_03_method_is_linear_yearly(self):
        """Templates are linear, yearly and not prorata (K2 10.23)."""
        for (name, _a, _b, _c, _y) in ASSET_TEMPLATES:
            profile = self._profiles(name)
            self.assertEqual(profile.method, 'linear')
            self.assertEqual(profile.method_time, 'year')
            self.assertEqual(profile.method_period, 'year')
            self.assertFalse(profile.prorata)

    # ── idempotency ────────────────────────────────────────────────────

    def test_04_second_run_creates_no_duplicates(self):
        """Running the creation again leaves the count unchanged."""
        before = self.Profile.search_count([
            ('company_id', '=', self.company.id)])
        _create_asset_templates(self.env, source='test')
        after = self.Profile.search_count([
            ('company_id', '=', self.company.id)])
        self.assertEqual(before, after)

    def test_05_user_change_survives_a_rerun(self):
        """A user's edit to a template is not overwritten."""
        datorer = self._profiles('Datorer')
        datorer.write({'method_number': 4})
        _create_asset_templates(self.env, source='test')
        datorer.invalidate_recordset()
        self.assertEqual(datorer.method_number, 4)

    def test_06_deleted_template_is_not_recreated(self):
        """A template the user deleted stays deleted."""
        datorer = self._profiles('Datorer')
        datorer.unlink()
        _create_asset_templates(self.env, source='test')
        self.assertFalse(self._profiles('Datorer'))

    # ── missing account is skipped safely ──────────────────────────────

    def test_07_missing_account_skips_only_that_template(self):
        """7839 missing: Installationer is skipped, the rest are created."""
        for (name, _a, _b, _c, _y) in ASSET_TEMPLATES:
            self._profiles(name).unlink()
        self._clear_markers()

        # Rename the expense account so the lookup for 7839 fails.
        account = _l10n_se_account(self.env, self.company, '7839')
        self.assertTrue(account, 'expected account 7839 in the chart')
        account.write({'code': '7839X'})

        with self.assertLogs(
                'odoo.addons.l10n_se_asset_management.hooks',
                level='WARNING') as logs:
            _create_asset_templates(self.env, source='test')

        self.assertFalse(self._profiles('Installationer'))
        self.assertTrue(self._profiles('Maskiner'))
        self.assertTrue(self._profiles('Datorer'))
        self.assertTrue(
            any('Installationer' in msg and '7839' in msg
                for msg in logs.output),
            'expected a warning naming the template and the code')

    # ── the cron entrypoint is safe to run after the hook ──────────────

    def test_08_hook_and_cron_do_not_double_create(self):
        """Running the cron method after post_init_hook creates nothing."""
        before = self.Profile.search_count([
            ('company_id', '=', self.company.id)])
        self.company._l10n_se_create_asset_templates()
        after = self.Profile.search_count([
            ('company_id', '=', self.company.id)])
        self.assertEqual(before, after)

    def test_09_cron_turns_itself_off(self):
        """After the cron method has run, the cron is inactive."""
        cron = self.env.ref(
            'l10n_se_asset_management.cron_create_asset_templates',
            raise_if_not_found=False)
        self.assertTrue(cron, 'expected the setup cron in the registry')
        cron.write({'active': True})
        self.company._l10n_se_create_asset_templates()
        cron.invalidate_recordset()
        self.assertFalse(cron.active)
