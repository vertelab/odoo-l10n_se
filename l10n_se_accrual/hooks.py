# -*- coding: utf-8 -*-
"""Skapa svenska periodiseringsmallar (account.deferred.profile).

Mallarna är konfigurationsdata: en ``account.deferred.profile`` bär
periodiseringskonto, kostnadskonto, journal och antal perioder, och en ny
periodisering skapas *fran* profilen.

Kontona slas upp pa **BAS-kod i bolagets egen kontoplan** - konton har
inga stabila xmlid. Saknas ett konto hoppas just den mallen over med en
varning; installationen far aldrig fallera pa en frammande kontoplan.

Kvartal ar 3 manadsstubbar och ar 12, eftersom svensk bokforing
periodiserar per manad (``method_period = 'month'``).

Idempotens: en ``ir.config_parameter``-markor per mall och bolag satts
nar mallen skapas. Finns markoren hoppas mallen over - darfor:

* en uppgradering skapar aldrig en dubblett;
* en anvandares andringar skrivs aldrig over;
* en mall anvandaren raderat skapas inte tillbaka.

Markoren far INTE vara ett ``ir.model.data``-xmlid: Odoo tar bort
xmlid-referensen nar posten raderas, sa den kan inte skilja "borttagen"
fran "aldrig skapad".
"""
import logging
import re

_logger = logging.getLogger(__name__)

# (namn, periodiseringskonto, kostnadskonto, antal perioder)
ACCRUAL_TEMPLATES = [
    ('Hyra kvartal', '1710', '5011', 3),
    ('Telefoni kvartal', '1790', '6212', 3),
    ('Försäkring år', '1730', '6310', 12),
    ('Leasing personbilar kvartal', '1720', '5615', 3),
    ('Datakommunikation kvartal', '1790', '6230', 3),
    ('Programvaror år', '1790', '5420', 12),
]

MARKER_PREFIX = 'l10n_se_accrual.template'


def _l10n_se_account(env, company, code):
    """Slå upp ett konto på BAS-kod i bolagets kontoplan."""
    Account = env['account.account'].with_company(company).sudo()
    return Account.search([
        ('code', '=', code),
        ('company_ids', 'in', company.id),
    ], limit=1)


def _l10n_se_general_journal(env, company):
    """Bolagets första allmänna journal (type = general) eller False."""
    return env['account.journal'].sudo().search([
        ('company_id', '=', company.id),
        ('type', '=', 'general'),
    ], limit=1)


def _template_key(company, name):
    """Nyckeln för en malls markör (namn + bolag)."""
    slug = re.sub(r'[^a-z0-9]+', '_', name.lower()).strip('_')
    return '%s.%s.%s' % (MARKER_PREFIX, slug, company.id)


def _template_done(env, company, name):
    """True om mallen redan har skapats en gång för det här bolaget."""
    return bool(env['ir.config_parameter'].sudo().get_param(
        _template_key(company, name)))


def _mark_template_done(env, company, name):
    env['ir.config_parameter'].sudo().set_param(
        _template_key(company, name), '1')


def _create_accrual_templates(env, source='l10n_se_accrual'):
    """Skapa periodiseringsmallarna för varje bolag som saknar dem."""
    base_profile = env['account.deferred.profile'].sudo()
    created = 0

    for company in env['res.company'].sudo().search([]):
        # Skapa i bolagets kontext - samma skal som avskrivningsmodulen
        # (company-beroende falt skrivs med self.env.company).
        Profile = base_profile.with_company(company)
        journal = _l10n_se_general_journal(env, company)
        if not journal:
            _logger.warning(
                '%s: hoppar over periodiseringsmallar for %s - '
                'ingen allman journal (type=general) finns.',
                source, company.name)
            continue

        for (name, deferred_code, expense_code, periods) in ACCRUAL_TEMPLATES:
            if _template_done(env, company, name):
                continue
            if Profile.search_count([
                ('name', '=', name),
                ('company_id', '=', company.id),
            ]):
                # Redan skapad (t.ex. av en tidigare version utan markör).
                # Markera sa den inte ateruppstar om anvandaren raderar den.
                _mark_template_done(env, company, name)
                continue

            account_deferred = _l10n_se_account(env, company, deferred_code)
            account_expense = _l10n_se_account(env, company, expense_code)

            missing = [
                code for code, account in (
                    (deferred_code, account_deferred),
                    (expense_code, account_expense),
                ) if not account
            ]
            if missing:
                _logger.warning(
                    '%s: hoppar over periodiseringsmall "%s" for %s - '
                    'konto saknas i kontoplanen: %s',
                    source, name, company.name, ', '.join(missing))
                continue

            Profile.create({
                'name': name,
                'company_id': company.id,
                'rec_type': 'deferred_expense',
                'account_depreciation_id': account_deferred.id,
                'account_expense_id': account_expense.id,
                'journal_id': journal.id,
                'method_period': 'month',
                'method_number': periods,
            })
            _mark_template_done(env, company, name)
            created += 1
            _logger.info(
                '%s: skapade periodiseringsmall "%s" for %s',
                source, name, company.name)

    return created


def post_init_hook(env):
    """Kor skapandet direkt vid installation."""
    _create_accrual_templates(env)
