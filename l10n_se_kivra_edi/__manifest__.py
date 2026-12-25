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
##############################################################################

{
    'name': 'l10n_se: Kivra — EDI delivery queue',
    'version': '18.0.1.0.0',
    'summary': 'Bridge: send Kivra invoices through the edi.envelope queue',
    'category': 'Accounting/Localizations',
    'author': 'Vertel Sverige AB',
    'website': 'https://vertel.se/apps/odoo-l10n_se/l10n_se_kivra_edi',
    'license': 'AGPL-3',
    'maintainer': 'Vertel Sverige AB',
    'repository': 'https://github.com/vertelab/odoo-l10n_se',
    'description': '''
Kivra — EDI delivery queue
==========================

Installs automatically when both ``l10n_se_kivra`` and ``edi_base`` are
installed. It lets the Kivra invoice go through the ``edi.envelope`` queue
(one envelope per invoice, sent by ``cron.task``) instead of posting
synchronously, so the stored payload is the envelope payload — a retry is
the same bytes through the same queue.

Without ``edi_base`` the Kivra module posts directly, as before.
''',
    'depends': ['l10n_se_kivra', 'edi_base'],
    'data': [
        'data/edi_channel_kivra.xml',
    ],
    'installable': True,
    'application': False,
    'auto_install': True,
}
