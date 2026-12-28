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
    'name': 'l10n_se: e-faktura (internetbank)',
    'version': '18.0.1.0.0',
    'summary': 'Sweden - send invoices as e-faktura in the internet bank '
               '(Bankgirot BGC Invoice) with a central address register',
    'category': 'Accounting/Localizations',
    'author': 'Vertel Sverige AB',
    'website': 'https://vertel.se/apps/odoo-l10n_se/l10n_se_efaktura',
    'license': 'AGPL-3',
    'maintainer': 'Vertel Sverige AB',
    'repository': 'https://github.com/vertelab/odoo-l10n_se',
    'description': '''
e-faktura (internetbank)
========================

Sends invoices to private persons as e-faktura in their internet bank
through Bankgirot's XML format BGC Invoice 1.3.10 (``EFAKTURA`` as the
sending method in Send & Print).

* A connection per company and environment (test / production).
* Recipient address on the partner (bank identity + personal identity
  number) and a central address register (CAR) lookup before anything is
  sent. The outcome `ja`/`nej`/`okänt` is stored with a validity period.
* A batch file: one ``section`` per document type, one ``document`` per
  invoice, ISO-8859-1, 240 character lines, change-protected by a seal
  (TK 00 / TK 99).
* Bankgirot reports only errors (``VB``/``VS``/``VD``). Silence is
  acceptance after the waiting window; printed invoices are never
  counted as delivered electronically.
''',
    'depends': ['account', 'l10n_se_ocr'],
    'data': [
        'security/l10n_se_efaktura_security.xml',
        'security/ir.model.access.csv',
        'views/l10n_se_efaktura_connection_views.xml',
        'views/res_company_views.xml',
        'views/res_partner_views.xml',
        'views/account_move_views.xml',
        'views/l10n_se_efaktura_delivery_views.xml',
        'views/l10n_se_efaktura_batch_views.xml',
        'views/l10n_se_efaktura_report_views.xml',
        'views/menu_views.xml',
        'data/cron.xml',
    ],
    'installable': True,
    'application': False,
    'auto_install': False,
}
