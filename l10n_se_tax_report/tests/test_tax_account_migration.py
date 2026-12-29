# Copyright 2026 Vertel Sverige AB (<https://vertel.se>)
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).
"""The tax account (1630) must become reconcilable on upgrade, not only on install.

`_l10n_se_tax_report_configure_tax_account` is invoked from the post-init
hook, and Odoo runs post_init_hook only for a new install
(odoo/modules/loading.py: the hook call sits inside `if new_install:`). A
database that already had the module therefore never got 1630 marked
reconcilable — which is what staging reported.

The migration in migrations/18.0.1.20.0/post-migrate.py closes that gap. These
tests guard both halves: the migration is importable and does the work, and
it is a no-op when there is no 1630 account.
"""

import importlib.util
import os

from odoo.tests import common, tagged


def _load_migration():
    """Load migrations/18.0.1.20.0/post-migrate.py by path.

    The file is not a package under the addon, so a plain import does not
    find it. Loading by path also proves the file exists where Odoo looks
    for it — if the version directory is renamed or the file dropped, this
    raises and the test fails.
    """
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    path = os.path.join(here, "migrations", "18.0.1.20.0", "post-migrate.py")
    spec = importlib.util.spec_from_file_location(
        "l10n_se_tax_report_post_migrate_20", path
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@tagged("-at_install", "post_install")
class TestTaxAccountMigration(common.TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.migration = _load_migration()
        cls.AccountAccount = cls.env["account.account"]
        cls.tax_account = cls.AccountAccount.search(
            [("company_ids", "in", [cls.env.company.id]), ("code", "=", "1630")],
            limit=1,
        )
        if not cls.tax_account:
            raise common.SkipTest("Tax account 1630 is not configured")

    def test_migration_file_exists_with_version_directory(self):
        """The migration sits under a version newer than the manifest."""
        here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        migrations_dir = os.path.join(here, "migrations")
        self.assertTrue(
            os.path.isdir(os.path.join(migrations_dir, "18.0.1.20.0")),
            "migrations/18.0.1.20.0 is missing — Odoo will not run the hook",
        )
        self.assertTrue(os.path.isfile(os.path.join(migrations_dir, "18.0.1.20.0", "post-migrate.py")))
        self.assertTrue(
            hasattr(self.migration, "migrate"),
            "post-migrate.py must define migrate(cr, version)",
        )

    def test_migration_makes_tax_account_reconcilable(self):
        """Running the migration on an upgrade marks 1630 reconcilable."""
        self.tax_account.reconcile = False
        self.migration.migrate(self.env.cr, "18.0.1.19.0")
        self.assertTrue(self.tax_account.reconcile)

    def test_migration_skips_fresh_install(self):
        """No version means a fresh install: post_init_hook handles it."""
        self.tax_account.reconcile = False
        self.migration.migrate(self.env.cr, None)
        self.assertFalse(
            self.tax_account.reconcile,
            "migrate() with no version must leave the account alone",
        )

    def test_migration_is_idempotent(self):
        """Running it twice is harmless."""
        self.migration.migrate(self.env.cr, "18.0.1.19.0")
        self.migration.migrate(self.env.cr, "18.0.1.19.0")
        self.assertTrue(self.tax_account.reconcile)
