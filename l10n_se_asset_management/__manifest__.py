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
    'name': 'l10n_se: Avskrivningsmallar',
    'version': '18.0.1.0.0',
    'summary': 'Sweden - Swedish depreciation profiles (BAS accounts)',
    'category': 'Accounting/Localizations',
    'author': 'Vertel Sverige AB',
    'website': 'https://vertel.se/apps/odoo-l10n_se/l10n_se_asset_management',
    'license': 'AGPL-3',
    'maintainer': 'Vertel Sverige AB',
    'repository': 'https://github.com/vertelab/odoo-l10n_se',
    'description': '''
Swedish Depreciation Templates
==============================

Adds ready-made ``account.asset.profile`` templates for the most common
Swedish fixed assets, so an accountant does not have to build every
profile by hand:

    Maskiner                 1210 / 1219 / 7831   5 år
    Inventarier och verktyg  1220 / 1229 / 7832   5 år
    Datorer                  1250 / 1259 / 7835   3 år
    Bilar och transportmedel 1240 / 1249 / 7834   5 år
    Installationer           1230 / 1239 / 7839   5 år

Accounts are looked up by BAS code in the company's own chart, so the
module works with ``extended_se``, ``extended_se_K2`` and
``extended_se_K3`` alike. A template whose accounts are missing is
skipped with a warning - the install never fails on a foreign chart.

The templates are created once per company (keyed on the profile name);
an upgrade never creates duplicates and never overwrites a profile the
user has changed or deleted.
''',
    'depends': [
        'l10n_se_extended',
        'account_asset_management',
    ],
    'data': [
        'data/cron_template_setup.xml',
    ],
    'post_init_hook': 'post_init_hook',
    'auto_install': ['account_asset_management'],
    'installable': True,
    'application': False,
}
