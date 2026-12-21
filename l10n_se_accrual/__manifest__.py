# -*- coding: utf-8 -*-
##############################################################################
#
#    Odoo, Open Source Enterprise Management Solution, third party addon
#    Copyright (C) 2026 Vertel Sverige AB (<https://vertel.se>).
#
#    This program is free software: you can redistribute it and/or modify
#    it under the terms of the GNU Affero General Public License as
#    published by the Free Software Foundation, either version 3 of the
#    License, or (at your option) any later version.
#
#    This program is distributed in the hope that it will be useful,
#    but WITHOUT ANY WARRANTY; without even the implied warranty of
#    MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the
#    GNU Affero General Public License for more details.
#
#    You should have received a copy of the GNU Affero General Public License
#    along with this program. If not, see <http://www.gnu.org/licenses/>.
#
##############################################################################

{
    'name': 'l10n_se: Periodiseringsmallar',
    'version': '18.0.1.0.0',
    'summary': 'Sweden - Swedish accrual (prepaid cost) profiles',
    'category': 'Accounting/Localizations',
    'author': 'Vertel Sverige AB',
    'website': 'https://vertel.se/apps/odoo-l10n_se/l10n_se_accrual',
    'license': 'AGPL-3',
    'maintainer': 'Vertel Sverige AB',
    'repository': 'https://github.com/vertelab/odoo-l10n_se',
    'description': '''
Swedish Accrual Templates
=========================

Adds ready-made ``account.deferred.profile`` templates for the most common
prepaid costs in Swedish bookkeeping:

    Hyra kvartal                  1710 / 5011    3 mån
    Telefoni kvartal              1790 / 6212    3 mån
    Försäkring år                 1730 / 6310   12 mån
    Leasing personbilar kvartal   1720 / 5615    3 mån
    Datakommunikation kvartal     1790 / 6230    3 mån
    Programvaror år               1790 / 5420   12 mån

A quarter is 3 monthly stubs and a year is 12, because Swedish
bookkeeping accrues per month.

Accounts are looked up by BAS code in the company's own chart. A template
whose accounts are missing is skipped with a warning; a company without
a general journal gets no templates at all (the journal is required by
the profile).

The templates are created once per company (keyed on the profile name);
an upgrade never creates duplicates and never overwrites a profile the
user has changed or deleted.
''',
    'depends': [
        'l10n_se_extended',
        'account_deferred_revenue_expenses',
    ],
    'data': [
        'data/cron_template_setup.xml',
    ],
    'post_init_hook': 'post_init_hook',
    'auto_install': ['account_deferred_revenue_expenses'],
    'installable': True,
    'application': False,
}
