# Copyright (C) 2026 Vertel Sverige AB (<https://vertel.se>).
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).
"""Create the Swedish periodisation templates (account.deferred.profile).

Accounts are company-dependent in Odoo 18 (``code_store``), so the BAS code
must be resolved *with* the company. A template is only created when every
account it names exists in that company's chart -- a company without the
Swedish chart gets nothing rather than a profile pointing at nothing.
"""

import logging


_logger = logging.getLogger(__name__)

MARKER = 'l10n_se_account_deferred.templates_created'

# (name, rec_type, period_account, expense_account, periods)
TEMPLATES = [
    ('Larm/bevakning — 3 månader', 'deferred_expense', '1720', '6590', 3),
    ('Försäkring — 12 månader', 'deferred_expense', '1730', '6310', 12),
    ('Hyra — 12 månader', 'deferred_expense', '1710', '5010', 12),
    ('IT-tjänster — 12 månader', 'deferred_expense', '1790', '6540', 12),
    ('Förutbetald intäkt — 12 månader', 'deferred_income', '2970', '3001', 12),
]


def _find_account(env, company, code):
    Account = env['account.account'].with_company(company).sudo()
    return Account.search([('code', '=', code)], limit=1)


def _find_journal(env, company):
    Journal = env['account.journal'].sudo()
    journal = Journal.search([
        ('company_id', '=', company.id),
        ('type', '=', 'general'),
        ('code', '=', 'DEF'),
    ], limit=1)
    if not journal:
        journal = Journal.search([
            ('company_id', '=', company.id),
            ('type', '=', 'general'),
        ], limit=1)
    return journal


def post_init_hook(env):
    ICP = env['ir.config_parameter'].sudo()
    if ICP.get_param(MARKER):
        return

    Profile = env['account.deferred.profile'].sudo()
    created = 0

    for company in env['res.company'].sudo().search([]):
        journal = _find_journal(env, company)
        if not journal:
            continue
        for name, rec_type, period_code, expense_code, periods in TEMPLATES:
            period_acc = _find_account(env, company, period_code)
            expense_acc = _find_account(env, company, expense_code)
            if not period_acc or not expense_acc:
                _logger.info(
                    'l10n_se_account_deferred: %s saknar konto %s/%s — hoppar över "%s".',
                    company.name, period_code, expense_code, name,
                )
                continue
            if Profile.search([
                ('company_id', '=', company.id),
                ('name', '=', name),
            ], limit=1):
                continue
            Profile.create({
                'name': name,
                'company_id': company.id,
                'rec_type': rec_type,
                'account_depreciation_id': period_acc.id,
                'account_expense_id': expense_acc.id,
                'journal_id': journal.id,
                'method_period': 'month',
                'method_number': periods,
                'stub_month_end': True,
            })
            created += 1

    ICP.set_param(MARKER, '1')
    _logger.info('l10n_se_account_deferred: %d mallar skapade.', created)
