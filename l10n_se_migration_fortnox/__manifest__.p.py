# -*- coding: utf-8 -*-
##############################################################################
#
#    Odoo, Open Source Enterprise Management Solution, third party addon
#    Copyright (C) 2024- Vertel Sverige AB (<http://vertel.se>).
#
##############################################################################

{
    'name': 'l10n_se: Fortnox Migration (accounting data)',
    'version': '1.3.0',
    'summary': 'Migrate accounting data from Fortnox (plus Visma/Bokio via SIE) to Odoo.',
    'category': 'Accounting',
    'author': 'Vertel Sverige AB',
    'website': 'https://vertel.se/apps/odoo-l10n_se/l10n_se_migration_fortnox',
    'license': 'AGPL-3',
    'maintainer': 'Vertel Sverige AB',
    'repository': 'https://github.com/vertelab/odoo-l10n_se',
    'description': '''
Fortnox Migration
=================

    Supported sources:
    - Fortnox (OAuth API)
    - Visma Spiris/eEkonomi (SIE import)
    - Bokio (SIE import)
    - Generic SIE import (any system)

    Migration wizard guides through:
    1. Select source system
    2. Authenticate / upload SIE file
    3. Map accounts and partners
    4. Import data (chart of accounts, journal entries, partners, invoices)

    Features:

        - Guided Wizards: Step-by-step dialogs for data entry.
        - UI Integration: Extends 2 view(s) in the Odoo interface.
    ''',
    'external_dependencies': {'python': ['requests']},
    'depends': [
        'l10n_se_sie',
        'l10n_se_extended',
        'account',
    ],
    'data': [
        # #if VERSION >= "20.0"
        # Odoo 20 bytte form pa ir.model.access: filnamnet bestammer modellen
        # (ir.access.csv, inte ir.model.access.csv), model_id ar ett bart
        # modellnamn, och perm_* ersatts av operation + domain. Bada filerna
        # ligger i security/; manifestet valjer.
        'security/ir.access.csv',
        # #else
        'security/ir.model.access.csv',
        # #endif
        'views/migration_wizard_views.xml',
        'views/migration_menus.xml',
    ],
    'installable': True,
    'application': False,
    'auto_install': False,
}
