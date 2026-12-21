# Copyright 2026 Vertel Sverige AB (https://vertel.se)
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl.html).

from odoo.tests import tagged, TransactionCase

from ..hooks import (
    ACCRUAL_TEMPLATES,
    MARKER_PREFIX,
    _create_accrual_templates,
    _l10n_se_account,
    _l10n_se_general_journal,
)


@tagged('post_install', '-at_install')
class TestAccrualTemplates(TransactionCase):
    """The Swedish accrual profiles are created, safe and idempotent."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env = cls.env(context=dict(cls.env.context, tracking_disable=True))
        cls.company = cls.env.ref('base.main_company')
        cls.Profile = cls.env['account.deferred.profile']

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
        """All six templates exist after install with the right periods."""
        for (name, _deferred, _expense, periods) in ACCRUAL_TEMPLATES:
            profiles = self._profiles(name)
            self.assertEqual(
                len(profiles), 1,
                'Expected exactly one profile named %r' % name)
            self.assertEqual(profiles.method_number, periods)

    def test_02_forsakring_ar_has_twelve_periods(self):
        forsakring = self._profiles('Försäkring år')
        self.assertEqual(forsakring.method_number, 12)

    def test_03_hyra_kvartal_points_at_its_accounts(self):
        """Hyra kvartal: 1710 as accrual account, 5011 as expense."""
        hyra = self._profiles('Hyra kvartal')
        self.assertEqual(hyra.account_depreciation_id.code, '1710')
        self.assertEqual(hyra.account_expense_id.code, '5011')
        self.assertEqual(hyra.method_period, 'month')
        self.assertEqual(hyra.method_number, 3)

    def test_04_all_are_deferred_expense_monthly(self):
        for (name, _d, _e, _p) in ACCRUAL_TEMPLATES:
            profile = self._profiles(name)
            self.assertEqual(profile.rec_type, 'deferred_expense')
            self.assertEqual(profile.method_period, 'month')
            self.assertTrue(profile.journal_id)

    # ── idempotency ────────────────────────────────────────────────────

    def test_05_second_run_creates_no_duplicates(self):
        before = self.Profile.search_count([
            ('company_id', '=', self.company.id)])
        _create_accrual_templates(self.env, source='test')
        after = self.Profile.search_count([
            ('company_id', '=', self.company.id)])
        self.assertEqual(before, after)

    def test_06_deleted_template_is_not_recreated(self):
        self._profiles('Telefoni kvartal').unlink()
        _create_accrual_templates(self.env, source='test')
        self.assertFalse(self._profiles('Telefoni kvartal'))

    def test_07_user_change_survives_a_rerun(self):
        hyra = self._profiles('Hyra kvartal')
        hyra.write({'method_number': 6})
        _create_accrual_templates(self.env, source='test')
        hyra.invalidate_recordset()
        self.assertEqual(hyra.method_number, 6)

    # ── missing account is skipped safely ──────────────────────────────

    def test_08_missing_account_skips_only_that_template(self):
        """5420 missing: Programvaror år is skipped, the rest are created."""
        for (name, _d, _e, _p) in ACCRUAL_TEMPLATES:
            self._profiles(name).unlink()
        self._clear_markers()

        account = _l10n_se_account(self.env, self.company, '5420')
        self.assertTrue(account, 'expected account 5420 in the chart')
        account.write({'code': '5420X'})

        with self.assertLogs(
                'odoo.addons.l10n_se_accrual.hooks',
                level='WARNING') as logs:
            _create_accrual_templates(self.env, source='test')

        self.assertFalse(self._profiles('Programvaror år'))
        self.assertTrue(self._profiles('Hyra kvartal'))
        self.assertTrue(
            any('Programvaror' in msg and '5420' in msg
                for msg in logs.output),
            'expected a warning naming the template and the code')

    # ── journal is required ────────────────────────────────────────────

    def test_09_no_journal_gives_no_templates(self):
        """A company without a general journal gets no templates."""
        self.assertTrue(
            _l10n_se_general_journal(self.env, self.company),
            'expected a general journal in the test company')
        for (name, _d, _e, _p) in ACCRUAL_TEMPLATES:
            self._profiles(name).unlink()
        self._clear_markers()

        # The company may have more than one general journal - park them all.
        journals = self.env['account.journal'].search([
            ('company_id', '=', self.company.id),
            ('type', '=', 'general'),
        ])
        journals.write({'type': 'bank'})

        with self.assertLogs(
                'odoo.addons.l10n_se_accrual.hooks',
                level='WARNING') as logs:
            _create_accrual_templates(self.env, source='test')

        for (name, _d, _e, _p) in ACCRUAL_TEMPLATES:
            self.assertFalse(self._profiles(name))
        self.assertTrue(
            any('journal' in msg.lower() for msg in logs.output),
            'expected a warning about the missing journal')

    # ── the cron entrypoint is safe to run after the hook ──────────────

    def test_10_hook_and_cron_do_not_double_create(self):
        """Running the cron method after post_init_hook creates nothing."""
        before = self.Profile.search_count([
            ('company_id', '=', self.company.id)])
        self.company._l10n_se_create_accrual_templates()
        after = self.Profile.search_count([
            ('company_id', '=', self.company.id)])
        self.assertEqual(before, after)

    def test_11_cron_turns_itself_off(self):
        """After the cron method has run, the cron is inactive."""
        cron = self.env.ref(
            'l10n_se_accrual.cron_create_accrual_templates',
            raise_if_not_found=False)
        self.assertTrue(cron, 'expected the setup cron in the registry')
        cron.write({'active': True})
        self.company._l10n_se_create_accrual_templates()
        cron.invalidate_recordset()
        self.assertFalse(cron.active)
