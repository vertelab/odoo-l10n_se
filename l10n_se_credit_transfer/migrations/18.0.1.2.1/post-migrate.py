# -*- coding: utf-8 -*-
# Copyright (C) 2026- Vertel Sverige AB
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).
"""Re-run the payment mode helpers (mode names, order flag, agreement flags).

Background
----------
``post_init_hook`` only runs on install. A database that already had this
module installed therefore never got a mode for a method added later -- and
Autogiro has been in ``data/account_payment_method.xml`` all along without
one. The method shows up in the journal, but no payment order can be built
from it, because an order is created from an ``account.payment.mode``.

What this does
--------------
Runs the same idempotent helpers the hook uses: ``_ensure_payment_modes``
(creates a missing mode), ``_ensure_payment_order_ok`` (a mode without the
flag cannot be picked in a payment order), ``_strip_company_from_mode_names``
(the name is company-scoped already -- the "(Company AB)" suffix the old hook
wrote is removed) and ``_ensure_agreement_flags``.

``_ensure_payment_modes`` only creates a mode where none exists for the
method *and* the company, so a database that already has its modes is not
duplicated -- but the name/flag repairs do apply to the existing ones, which
is the point of this version.
"""

import logging

from odoo import api, SUPERUSER_ID

from odoo.addons.l10n_se_credit_transfer.hooks import (
    _ensure_agreement_flags,
    _ensure_payment_modes,
    _ensure_payment_order_ok,
    _strip_company_from_mode_names,
)

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    if not version:
        return
    env = api.Environment(cr, SUPERUSER_ID, {})
    _ensure_payment_modes(env)
    _ensure_payment_order_ok(env)
    _strip_company_from_mode_names(env)
    _ensure_agreement_flags(env)
    _logger.info(
        "l10n_se_credit_transfer: payment modes verified for all Swedish "
        "payment methods."
    )
