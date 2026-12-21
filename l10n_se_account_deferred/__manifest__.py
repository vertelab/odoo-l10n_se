# Copyright (C) 2026 Vertel Sverige AB (<https://vertel.se>).
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).
{
    'name': 'l10n_se: Periodisering — färdiga mallar',
    'version': '18.0.1.0.0',
    'summary': 'Swedish periodisation templates (account.deferred.profile) for BAS',
    'category': 'Accounting/Localizations',
    'author': 'Vertel Sverige AB',
    'website': 'https://vertel.se/apps/odoo-l10n_se/l10n_se_account_deferred',
    'license': 'AGPL-3',
    'maintainer': 'Vertel Sverige AB',
    'repository': 'https://github.com/vertelab/odoo-l10n_se',
    'description': """
Periodisering — färdiga mallar
===============================

Adds ready-made ``account.deferred.profile`` templates with Swedish BAS
account numbers, so an accountant can periodise a supplier invoice in one
click instead of building the profile by hand.

The accounts are resolved per company at install (BAS codes are
company-dependent in Odoo 18); a profile is only created when every
account it names exists in that company's chart. A company that does not
use the Swedish chart simply gets nothing.

Templates
---------
- Larm/bevakning — 3 månader     1720 -> 6590
- Försäkring — 12 månader        1730 -> 6310
- Hyra — 12 månader              1710 -> 5010
- IT-tjänster — 12 månader       1790 -> 6540
- Förutbetald intäkt — 12 mån    2970 -> 3001 (deferred income)
""",
    'depends': ['account_deferred_revenue_expenses'],
    'data': [],
    'post_init_hook': 'post_init_hook',
    'installable': True,
    'application': False,
    'auto_install': False,
}
