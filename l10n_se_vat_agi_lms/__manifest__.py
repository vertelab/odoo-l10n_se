# Copyright (C) 2026 Vertel Sverige AB (<https://vertel.se>).
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).
{
    'name': 'l10n_se: Moms och arbetsgivardeklaration — Utbildning (LMS)',
    'version': '18.0.1.0.1',
    'summary': 'Swedish VAT return and employer declaration (AGI) training',
    'category': 'Accounting/Training',
    'author': 'Vertel Sverige AB',
    'website': 'https://vertel.se',
    'license': 'AGPL-3',
    'maintainer': 'Vertel Sverige AB',
    'repository': 'https://github.com/vertelab/odoo-l10n_se',
    'description': """
Moms och arbetsgivardeklaration — Utbildning (LMS)
==================================================

Kurs i svensk momsredovisning och arbetsgivardeklaration i Odoo:
momsens grunder, momssatser och 26xx-konton, momsrapporten,
momsdeklarationen ruta för ruta (SKV 4700) och AGI.

5 sektioner, 16 slides (article).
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
