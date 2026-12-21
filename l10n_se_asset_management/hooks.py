# -*- coding: utf-8 -*-
"""Skapa svenska avskrivningsmallar (account.asset.profile).

Mallarna är konfigurationsdata: en ``account.asset.profile`` bär konton,
metod och nyttjandeperiod, och en ny avskrivning skapas *från* profilen.

Kontona slås upp på **BAS-kod i bolagets egen kontoplan** - konton har
inga stabila xmlid (de skapas av chart template-laddaren och varierar
mellan extended_se / _K2 / _K3). Saknas ett konto hoppas just den mallen
över med en varning; installationen får aldrig fallera på en främmande
kontoplan.

Idempotens: en ``ir.config_parameter``-markör per mall och bolag sätts
när mallen skapas. Finns markören hoppas mallen över - därför:

* en uppgradering skapar aldrig en dubblett;
* en användares ändringar skrivs aldrig över (posten rörs inte);
* en mall användaren raderat skapas inte tillbaka (markören finns kvar).

⚠️ Markören får INTE vara ett ``ir.model.data``-xmlid: Odoo tar bort
xmlid-referensen när posten raderas, så den kan inte skilja "borttagen"
från "aldrig skapad". ``ir.config_parameter`` överlever raderingen.

Skapandet körs både från post_init_hook och från en engångs-ir.cron:
post_init_hook skriver i installationens transaktion, och vid ``--init``
kan den rullas tillbaka. Cronen kör i en egen transaktion och stänger av
sig själv (samma lösning som l10n_se_default_k2/_k3).
"""
import logging
import re

_logger = logging.getLogger(__name__)

# (namn, anskaffningskonto, ack. avskrivning, kostnadskonto, nyttjandeperiod)
#
# Nyttjandeperiod: K2 10.27 tillåter 5 års standardnyttjandeperiod för
# maskiner/inventarier; datorer sätts till 3 år (kortare ekonomisk liv).
# Linjär metod, helt år (prorata=False) enligt K2 10.23.
ASSET_TEMPLATES = [
    ('Maskiner', '1210', '1219', '7831', 5),
    ('Inventarier och verktyg', '1220', '1229', '7832', 5),
    ('Datorer', '1250', '1259', '7835', 3),
    ('Bilar och transportmedel', '1240', '1249', '7834', 5),
    ('Installationer', '1230', '1239', '7839', 5),
]

# Plus-/minuskonto vid avyttring (valfria - mallen skapas ändå)
PLUS_VALUE_ACCOUNT = '3973'
MIN_VALUE_ACCOUNT = '7973'

MARKER_PREFIX = 'l10n_se_asset_management.template'


def _l10n_se_account(env, company, code):
    """Slå upp ett konto på BAS-kod i bolagets kontoplan.

    Returnerar account.account-posten eller False.
    """
    Account = env['account.account'].with_company(company).sudo()
    return Account.search([
        ('code', '=', code),
        ('company_ids', 'in', company.id),
    ], limit=1)


def _l10n_se_general_journal(env, company):
    """Bolagets första allmänna journal (type = general) eller False.

    ``account.asset.profile.journal_id`` är obligatorisk och dess domän
    kräver en allmän journal.
    """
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


def _create_asset_templates(env, source='l10n_se_asset_management'):
    """Skapa avskrivningsmallarna för varje bolag som saknar dem."""
    base_profile = env['account.asset.profile'].sudo()
    created = 0

    for company in env['res.company'].sudo().search([]):
        # Profilen maste skapas i bolagets kontext: OCA:s create() skriver
        # det company-beroende faltet asset_profile_id pa kontot med
        # self.env.company, och _check_company faller om det ar fel bolag.
        Profile = base_profile.with_company(company)
        journal = _l10n_se_general_journal(env, company)
        if not journal:
            _logger.warning(
                '%s: hoppar over avskrivningsmallar for %s - '
                'ingen allman journal (type=general) finns.',
                source, company.name)
            continue

        for (name, asset_code, accum_code, expense_code,
             years) in ASSET_TEMPLATES:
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

            account_asset = _l10n_se_account(env, company, asset_code)
            account_accum = _l10n_se_account(env, company, accum_code)
            account_expense = _l10n_se_account(env, company, expense_code)

            missing = [
                code for code, account in (
                    (asset_code, account_asset),
                    (accum_code, account_accum),
                    (expense_code, account_expense),
                ) if not account
            ]
            if missing:
                _logger.warning(
                    '%s: hoppar over avskrivningsmall "%s" for %s - '
                    'konto saknas i kontoplanen: %s',
                    source, name, company.name, ', '.join(missing))
                continue

            vals = {
                'name': name,
                'company_id': company.id,
                'journal_id': journal.id,
                'account_asset_id': account_asset.id,
                'account_depreciation_id': account_accum.id,
                'account_expense_depreciation_id': account_expense.id,
                'method': 'linear',
                'method_time': 'year',
                'method_period': 'year',
                'method_number': years,
                'prorata': False,
            }
            plus = _l10n_se_account(env, company, PLUS_VALUE_ACCOUNT)
            if plus:
                vals['account_plus_value_id'] = plus.id
            minus = _l10n_se_account(env, company, MIN_VALUE_ACCOUNT)
            if minus:
                vals['account_min_value_id'] = minus.id

            Profile.create(vals)
            _mark_template_done(env, company, name)
            created += 1
            _logger.info(
                '%s: skapade avskrivningsmall "%s" for %s',
                source, name, company.name)

    return created


def post_init_hook(env):
    """Kor skapandet direkt vid installation (fungerar i en korande Odoo).

    Vid ``--init`` rullas skrivningarna tillbaka - da tar engangs-cronen
    over vid nasta uppstart.
    """
    _create_asset_templates(env)
