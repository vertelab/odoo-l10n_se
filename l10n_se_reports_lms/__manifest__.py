# -*- coding: utf-8 -*-
# Copyright (C) 2026 Vertel Sverige AB (<https://vertel.se>).
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).
{
    'name': 'l10n_se: Rapporter — Utbildning (LMS)',
    'version': '18.0.1.0.0',
    'summary': 'Swedish accounting reports training — balance sheet, P&L, general ledger',
    'category': 'Accounting/Training',
    'author': 'Vertel Sverige AB',
    'website': 'https://vertel.se',
    'license': 'AGPL-3',
    'maintainer': 'Vertel Sverige AB',
    'repository': 'https://github.com/vertelab/odoo-l10n_se',
    'description': """
Rapporter — Utbildning (LMS)
============================

Kurs i bokföringsrapporter: balans- och resultatrapport (dynamisk rapport),
MIS-rapport (K2/K3), huvudbok och verifikationslista.

5 sektioner, 16 slides (article, infographic, quiz).
""",
    'depends': ['website_slides', 'website_slides_survey'],
    'data': [
        'data/slide_channel.xml',
        'data/slide_slides_s1.xml',
        'data/slide_slides_s2.xml',
        'data/slide_slides_s3.xml',
        'data/slide_slides_s4.xml',
        'data/slide_slides_s5.xml',
    ],
    'installable': True,
    'auto_install': False,
    'application': False,
}
