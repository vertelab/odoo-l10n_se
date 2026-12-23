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
    'name': 'l10n_se: Reference Rate (Riksbank)',
    'version': '18.0.1.0.0',
    'summary': 'Sweden - Riksbank reference rate (SECBREFEFF) as dated observations',
    'category': 'Accounting/Localizations',
    'description': '''
Swedish Reference Rate — Riksbank SECBREFEFF
============================================

Stores the Riksbank's reference rate (referensränta, Räntelag 1975:635 9 §)
as dated observations and answers "which rate was in force on this date?".

The reference rate is set half-yearly (1 January and 1 July) and is the
policy rate at the end of the previous half year, rounded up to the nearest
half per cent. Riksbank publishes it as a daily series, SECBREFEFF, where
the value is constant within each half year. This module stores the
observations as they come — no half-year arithmetic of its own.

A daily cron fills in missing observations. An API error is logged and
changes nothing: a rate that has been stored is never overwritten.

Other modules read the rate through ``l10n_se.reference.rate.get_rate(date)``
and must treat an empty return as "no rate known" rather than guessing.

Depends on account only (the menu lives in Ekonomi → Konfigurering) —
the rate table is reference data shared by the Swedish modules
(interest on arrears, tax).
    ''',
    'author': 'Vertel Sverige AB',
    'website': 'https://vertel.se/apps/odoo-l10n_se/l10n_se_reference_rate',
    'license': 'AGPL-3',
    'maintainer': 'Vertel Sverige AB',
    'repository': 'https://github.com/vertelab/odoo-l10n_se',
    'depends': ['account'],
    'external_dependencies': {
        'python': ['requests'],
    },
    'data': [
        'security/ir.model.access.csv',
        'views/l10n_se_reference_rate_views.xml',
        'data/ir_cron.xml',
    ],
    'installable': True,
    'application': False,
    'auto_install': False,
}
