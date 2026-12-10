{
    'name': 'l10n_se: Account Demo Data',
'author': 'Vertel Sverige AB',
'website': 'https://vertel.se/apps/odoo-l10n_se/l10n_se_demo_account',
    'version': '2.9.21',
    'category': 'Accounting/Localization',
    'license': 'AGPL-3',
    'summary': 'Swedish demo accounting data — journal entries, invoices and partners for a fictional demo company.',
    'description': '''
Account Demo Data
=================

    l10n_se Account Demo Data — 1 273 journal entries (2023–2025) for a fictional demo company.

    Loads on first install via post_init_hook. Resolves accounts and taxes
    to l10n_se equivalents automatically — no duplicate chart of accounts.

    Data:
    - 1273 journal entries + invoices (2023-2025)
    - 3 journals (Allmän journal, Leverantörs Betalningar, Bankgiro)
    - 11 products
    - 110 partners
    - 1 fiscal position, 1 payment term

    Features:

        - Extends Odoo: Builds on account.move.
    ''',
    # purchase and stock: the demo creates a purchase order per vendor bill
    # that carries articles, and stock moves from the STJ entries, so the
    # goods can be matched against an order and the stock value against
    # account 1459.
    'depends': ['account', 'l10n_se', 'l10n_se_demo_company',
                'purchase', 'stock'],
    'data': [
        'data/account_demo.xml',
    ],
    'demo': [],
    'installable': True,
    'application': False,
    'auto_install': False,
}
