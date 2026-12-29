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
    'name': 'l10n_se: Mynt Partner API',
    'version': '18.0.1.2.0',
    'summary': 'Mynt Partner API — card transaction webhook and booking',
    'category': 'Accounting/Localizations',
    'author': 'Vertel Sverige AB',
    'website': 'https://vertel.se/apps/odoo-l10n_se/l10n_se_mynt_api',
    'license': 'AGPL-3',
    'maintainer': 'Vertel Sverige AB',
    'repository': 'https://github.com/vertelab/odoo-l10n_se',
    'description': '''
Mynt Partner API
================

The shared base for Mynt's three integration levels (Light, Native, White
Label): a connection per company and environment, a thin idempotent client,
the transaction webhook and the booking into the same `account.card.statement`
and `account.move` that the CSV/ZIP import in ``l10n_se_mynt`` creates.

Light is the default level: Mynt owns login, cards, SCA and 3DS, and we own
the company and person creation, the e-mail invitation, the webhook and the
booking. On White Label Mynt's web and mobile app is delivered in our brand —
we set the brand domain, the assets, the colours and the fonts, and the
module selection is kept explicit until Mynt's catalogue is verified. What a
level may do is defined in the level's own change.
''',
    'depends': [
        'l10n_se_mynt',
        'account_journal_card_type',
    ],
    'data': [
        'security/l10n_se_mynt_api_security.xml',
        'security/ir.model.access.csv',
        'views/l10n_se_mynt_api_connection_views.xml',
        'views/l10n_se_mynt_api_transaction_views.xml',
        'views/l10n_se_mynt_api_event_views.xml',
        'views/l10n_se_mynt_api_document_views.xml',
        'views/res_company_views.xml',
        'views/menu.xml',
        'data/cron.xml',
    ],
    'installable': True,
    'application': False,
}
