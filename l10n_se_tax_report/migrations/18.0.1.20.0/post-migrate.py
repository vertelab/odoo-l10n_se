# Copyright 2026 Vertel Sverige AB (<https://vertel.se>)
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).
"""Make the tax account (1630) reconcilable on upgrade.

`_l10n_se_tax_report_configure_tax_account` is called from the post-init
hook, and Odoo runs post_init_hook **only for a new install**
(odoo/modules/loading.py: `if new_install:` before the hook call). A database
that already had this module therefore never got 1630 marked reconcilable,
even though the feature is the whole point of the hook.

That is what was reported in staging: the VAT settlement hook in
account_reconcile_enhanced looks at the 1630 lines and finds nothing to
reconcile because the account itself is not reconcilable, so the account can
not be picked as a counterpart in the reconciliation view either.

This migration runs for every database that upgrades past this version, so
the account is fixed without asking the user to press the Settings button.

Idempotent: `_l10n_se_tax_report_configure_tax_account` writes nothing when
1630 is already reconcilable, and the migration leaves the database alone if
the account does not exist (a company that has no Swedish chart installed).
"""

import logging

from odoo import api, SUPERUSER_ID

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    if not version:
        # Fresh install: post_init_hook does this already.
        return

    env = api.Environment(cr, SUPERUSER_ID, {})
    Account = env["account.account"]

    # The account may legitimately be missing (no Swedish chart in this
    # database). `_configure` raises UserError in that case, which would
    # abort the whole upgrade -- so check first instead of catching.
    if not Account.search_count([("code", "=", "1630")]):
        _logger.info(
            "l10n_se_tax_report post-migrate: no 1630 account in this "
            "database, nothing to configure."
        )
        return

    accounts = Account._l10n_se_tax_report_configure_tax_account()
    _logger.info(
        "l10n_se_tax_report post-migrate: tax account reconcilable: %s",
        ", ".join(accounts.mapped("code")),
    )
