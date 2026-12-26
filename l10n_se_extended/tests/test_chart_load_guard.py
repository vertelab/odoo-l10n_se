# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).
"""The chart load guard refuses a load that brings far less than it declares.

On 2026-11-17 `try_loading("extended_se_K2")` unlinked a company's 337
accounts, loaded 1, and returned normally. `_load` now compares the result
with the account rows the template declares and raises UserError, rolling
the load back through a savepoint.
"""

from odoo.exceptions import UserError
from odoo.tests.common import TransactionCase, tagged


@tagged("post_install", "-at_install", "l10n_se_extended")
class TestChartLoadGuard(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.chart = cls.env["account.chart.template"]

    def _company(self, name):
        return self.env["res.company"].create({
            "name": name,
            "country_id": self.env.ref("base.se").id,
        })

    def test_01_the_guard_wraps_swedish_charts(self):
        self.assertIn("extended_se", self.chart._SE_NO_INTERIM_TEMPLATES)
        self.assertIn("extended_se_K2", self.chart._SE_NO_INTERIM_TEMPLATES)
        self.assertIn("chart_template_K3", self.chart._SE_NO_INTERIM_TEMPLATES)

    def test_02_a_broken_load_raises(self):
        """1 loaded of 1182 declared — the 2026-11-17 outcome."""
        company = self._company("Guard Broken")
        with self.assertRaises(UserError):
            self.chart._se_verify_loaded_accounts(
                "extended_se_K2", company, 1182, 1)

    def test_03_a_template_declaring_nothing_raises(self):
        company = self._company("Guard Empty")
        with self.assertRaises(UserError):
            self.chart._se_verify_loaded_accounts(
                "extended_se_K2", company, 0, 0)

    def test_04_a_complete_load_passes(self):
        company = self._company("Guard OK")
        self.chart._se_verify_loaded_accounts(
            "extended_se_K2", company, 1182, 1192)

    def test_05_a_smaller_chart_still_passes(self):
        """The guard measures against the template, not the previous chart:
        switching 1184 accounts for a 97-account chart must not trip it."""
        company = self._company("Guard Smaller")
        self.chart._se_verify_loaded_accounts(
            "extended_se", company, 97, 97)

    def test_06_the_real_load_still_works(self):
        company = self._company("Guard Real")
        self.chart.try_loading("extended_se_K2", company)
        accounts = self.env["account.account"].with_company(company).search(
            [("company_ids", "in", company.ids)])
        self.assertGreater(len(accounts), 100)

    def test_07_a_company_with_entries_cannot_change_chart(self):
        """se_K2 has 999999 as equity_unaffected, extended_se_K2 has 2091.
        Switching a company that has already booked entries tripped
        ValidationError deep inside the load; it must be refused up front."""
        company = self._company("Guard Has Entries")
        self.chart.try_loading("se_K2", company)
        accounts = self.env["account.account"].with_company(company).search(
            [("company_ids", "in", company.ids)])
        bank = accounts.filtered(lambda a: a.code == "1930")[:1] or accounts[0]
        other = accounts.filtered(lambda a: a.code == "1510")[:1] or accounts[-1]
        journal = self.env["account.journal"].search(
            [("company_id", "=", company.id), ("type", "=", "general")], limit=1
        ) or self.env["account.journal"].search(
            [("company_id", "=", company.id)], limit=1)
        move = self.env["account.move"].with_company(company).create({
            "move_type": "entry",
            "journal_id": journal.id,
            "line_ids": [
                (0, 0, {"account_id": bank.id, "debit": 100.0, "name": "x"}),
                (0, 0, {"account_id": other.id, "credit": 100.0, "name": "x"}),
            ],
        })
        move.action_post()

        with self.assertRaises(UserError):
            self.chart.try_loading("extended_se_K2", company)

        company.invalidate_recordset()
        self.assertEqual(company.chart_template, "se_K2")
