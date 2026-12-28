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
    'name': 'l10n_se: Sweden - ROT/RUT deduction',
    'version': '18.0.1.0.0',
    'summary': 'Swedish ROT/RUT (husavdrag) on invoices and the '
               'Skatteverket payout request (schema 1.1)',
    'category': 'Accounting/Localizations',
    'author': 'Vertel Sverige AB',
    'website': 'https://vertel.se/apps/odoo-l10n_se/l10n_se_rotrut',
    'license': 'AGPL-3',
    'maintainer': 'Vertel Sverige AB',
    'repository': 'https://github.com/vertelab/odoo-l10n_se',
    'description': '''
ROT/RUT
=======

* A sale journal can be marked as a ROT/RUT journal with accounts for work
  cost, material and the receivable (BAS 1513, split invoice).
* An invoice line carries a Skatteverket work code (schema 1.1), a deduction
  percentage and a material flag.
* The deduction is one negative invoice line on 1513 — the work lines and the
  totals are left alone.
* A payout request is built as XML per schema 1.1 (namespace
  ``.../skattered/begaran/1.1``) and stored on the invoice with a checksum.
* Skatteverket's decision file (JSON) is imported and the approved amount is
  put on the right invoice.
* There is **no submission API**: the file is uploaded in the e-service
  "Rot och rut - företag".
''',
    'depends': ['account', 'l10n_se'],
    'post_init_hook': 'post_init_hook',
    'data': [
        'security/ir.model.access.csv',
        'data/l10n_se_rotrut_code_data.xml',
        'views/account_journal_views.xml',
        'views/l10n_se_rotrut_code_views.xml',
        'views/account_move_views.xml',
        'views/res_company_views.xml',
        'views/l10n_se_rotrut_request_views.xml',
        'wizard/l10n_se_rotrut_request_wizard_views.xml',
        'wizard/l10n_se_rotrut_beslut_import_views.xml',
        'views/menu.xml',
    ],
    'installable': True,
    'application': False,
    'auto_install': False,
}
