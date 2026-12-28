# -*- coding: utf-8 -*-
# Copyright (C) 2026 Vertel Sverige AB
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).
"""Create BAS 3221/3222 where they are missing.

The 18.0 chart has no work-cost or material account for ROT/RUT (BAS 3221
and 3222). They are created here, per company, only when the code is free.
An existing account is never touched: the journal picks its accounts, and
nothing in this module changes an account's type.
"""

import logging

from odoo import _

_logger = logging.getLogger(__name__)

ACCOUNTS = (
    ('3221', 'Arbetskostnad ROT/RUT'),
    ('3222', 'Material ROT/RUT'),
)


def post_init_hook(env):
    Account = env['account.account'].sudo()
    for company in env['res.company'].sudo().search([]):
        for code, name in ACCOUNTS:
            existing = Account.with_company(company).search([
                ('code', '=', code),
                ('company_ids', 'in', company.id),
            ], limit=1)
            if existing:
                continue
            try:
                Account.with_company(company).create({
                    'name': name,
                    'code': code,
                    'account_type': 'income',
                    'reconcile': False,
                    'company_ids': [(6, 0, [company.id])],
                })
            except Exception as exc:  # noqa: BLE001 - the hook must never block install
                _logger.warning(
                    "l10n_se_rotrut: could not create %s for %s: %s",
                    code, company.name, exc)
