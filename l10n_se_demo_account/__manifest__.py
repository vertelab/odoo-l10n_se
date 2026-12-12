{
    'name': 'l10n_se: Account Demo Data',
'author': 'Vertel Sverige AB',
'website': 'https://vertel.se/apps/odoo-l10n_se/l10n_se_demo_account',
    'version': '2.12.3',
    'category': 'Accounting/Localization',
    'license': 'AGPL-3',
    'summary': 'Swedish demo accounting data — journal entries, invoices and partners for a fictional demo company.',
    'description': '''
Account Demo Data
=================

    Swedish demo accounting data for a fictional demo company: 17 quarters
    (2023Q4-2027Q4) of customer and supplier invoices, journal entries,
    bank transactions, articles, purchase orders and stock moves.

    Loads quarter by quarter through the demo data wizard. Accounts and
    taxes are resolved to the l10n_se chart automatically -- no duplicate
    chart of accounts.

    Data, for the whole series:
    - 29 880 journal entries
    - 2 473 products, 19 124 linked invoice lines
    - 191 purchase orders, 13 294 stock moves
    - 648 partners, 22 payment terms
    - ISO 20022 files (pain.001, camt.053) for 2026Q2-2026Q4

    Notes:
    - Purchase orders are confirmed but receive nothing: the stock movement
      is already booked in the STJ entries, and a receipt would count it
      twice. "0 received" is by design.
    - Removing a quarter takes its entries, orders and stock moves and
      leaves the products -- they are the registry, not a transaction.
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
