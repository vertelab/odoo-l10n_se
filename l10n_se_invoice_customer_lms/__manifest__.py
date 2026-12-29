# -*- coding: utf-8 -*-
# Copyright (C) 2026 Vertel Sverige AB (<https://vertel.se>).
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).
{
    'name': 'l10n_se: Kundfaktura — Utbildning (LMS)',
    'version': '18.0.1.0.1',
    'summary': 'Swedish customer invoicing training — invoice fields, manual invoice, sales order flow',
    'category': 'Accounting/Training',
    'author': 'Vertel Sverige AB',
    'website': 'https://vertel.se',
    'license': 'AGPL-3',
    'maintainer': 'Vertel Sverige AB',
    'repository': 'https://github.com/vertelab/odoo-l10n_se',
    'description': """
Kundfaktura — Utbildning (LMS)
==============================

Kurs i kundfakturering i Odoo: fakturans fält enligt ML 17 kap 24§,
manuell faktura, kreditfaktura och delbetalning, säljorder till faktura.

5 sektioner, 17 slides (article).
""",
    'depends': ['website_slides'],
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
