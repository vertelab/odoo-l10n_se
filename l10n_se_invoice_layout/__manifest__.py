# -*- coding: utf-8 -*-
##############################################################################
#
#    Vertel Sverige AB (<https://vertel.se>).
#
#    This program is free software: you can redistribute it and/or modify
#    it under the terms of the GNU Affero General Public License as
#    published by the Free Software Foundation, either version 3 of the
#    License, or (at your option) any later version.
#
#    This program is distributed in the hope that it will be useful,
#    but WITHOUT ANY WARRANTY; without even the implied warranty of
#    MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
#    GNU Affero General Public License for more details.
#
#    You should have received a copy of the GNU Affero General Public License
#    along with this program. If not, see <http://www.gnu.org/licenses/>.
#
##############################################################################

{
    'name': 'l10n_se: Invoice layout (org number + bankgiro)',
    'version': '18.0.1.0.0',
    # Version ledger: 18.0 = Odoo version. 1 = Major. 0 = Minor. 0 = Bug fixes
    'summary': 'Swedish invoice footer: organisation number and bankgiro number.',
    'category': 'Accounting/Localizations',
    'author': 'Vertel Sverige AB',
    'website': 'https://vertel.se/apps/odoo-l10n_se/l10n_se_invoice_layout',
    'license': 'AGPL-3',
    'maintainer': 'Vertel Sverige AB',
    'repository': 'https://github.com/vertelab/odoo-l10n_se',
    'description': '''
Swedish invoice layout
======================

Two additions to the customer invoice PDF, both required for a Swedish
invoice to be usable for payment:

1. **Organisation number in the footer.** Printed from the company's
   ``company_registry`` field, which is what the Swedish localisation uses
   for organisationsnummer. ``org_number`` is a computed field derived from
   the VAT number and is empty whenever VAT is not set — it is therefore not
   a reliable source for the footer.

2. **Bankgiro number on the invoice.** Printed from the journal of the
   invoice (``move.journal_id.bankgiro_account_id``), falling back to the
   company's first bankgiro account. The field is provided by
   ``l10n_se_credit_transfer``; this module degrades gracefully to an empty
   value when that module is not installed, so it can be installed on its
   own.

The footer text itself is still ``company.report_footer`` — this module only
appends the two lines, it does not replace the footer.

Known limitation: the invoice layout is not part of the standard Odoo test
suite, so the rendering is verified manually (print an invoice to PDF) rather
than by a unit test.
    ''',
    'depends': ['account', 'l10n_se'],
    'data': [
        'views/report_invoice.xml',
    ],
    'installable': True,
    'application': False,
    'auto_install': False,
}
