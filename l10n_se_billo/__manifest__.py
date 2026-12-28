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
    'name': 'l10n_se: Billo',
    'version': '18.0.1.0.0',
    'summary': 'Sweden - send invoices (and letters) to recipients through Billo',
    'category': 'Accounting/Localizations',
    'author': 'Vertel Sverige AB',
    'website': 'https://vertel.se/apps/odoo-l10n_se/l10n_se_billo',
    'license': 'AGPL-3',
    'maintainer': 'Vertel Sverige AB',
    'repository': 'https://github.com/vertelab/odoo-l10n_se',
    'description': '''
Billo
=====

Sends invoices to private persons through Billo's Sender API from the
ordinary Send & Print flow (one sending method: ``billo``).

* A connection per company and environment (sandbox / production).
* Recipient matching (``usermatch`` on the personal identity number from
  ``partner_ssn``) before anything is sent — ``retain`` is never used for a
  payable type.
* Invoice payload with PDF, bankgiro/plusgiro and an ``SE_OCR`` reference
  from ``l10n_se_ocr`` — the same number that is printed on the invoice.
* The payload is stored before the call so a retry sends the same bytes
  (Billo's duplicate control is payload based).
* Payment webhooks are signed (Standard Webhooks) and processed
  asynchronously; ``InvoicePaid`` registers the payment on the invoice.
''',
    'depends': ['account', 'l10n_se_ocr'],
    'data': [
        'security/l10n_se_billo_security.xml',
        'security/ir.model.access.csv',
        'views/l10n_se_billo_connection_views.xml',
        'views/res_partner_views.xml',
        'views/account_move_views.xml',
        'views/res_company_views.xml',
        'views/l10n_se_billo_delivery_views.xml',
        'views/l10n_se_billo_webhook_event_views.xml',
        'views/menu_views.xml',
        'data/cron.xml',
    ],
    'installable': True,
    'application': False,
    'auto_install': False,
}
