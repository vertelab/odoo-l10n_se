# Copyright (C) 2026 Vertel Sverige AB (<https://vertel.se>).
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).
"""Push the 1.1.0 slide content onto the already-installed slides.

The slides are declared with ``noupdate="1"``: on an upgrade Odoo does NOT
overwrite ``html_content``, so the screenshots added in 1.1.0 would only
appear in a fresh install. Unlinking and re-creating the slides would work,
but it also throws away each participant's progress (``slide.slide.partner``
rows keyed on the slide).

Instead this reads the XML files the module ships and writes ``html_content``
(and ``description``) onto the existing rows, looked up by xmlid. Only fields
present in the XML are written -- nothing else is touched.
"""

import logging
from pathlib import Path

from lxml import etree

from odoo import api, SUPERUSER_ID

_logger = logging.getLogger(__name__)

MODULE = 'l10n_se_reports_lms'
FIELDS = ('html_content', 'description')


def _iter_records():
    """Yield (xmlid_name, {field: text}) from the module's data files."""
    data_dir = Path(__file__).resolve().parents[2] / 'data'
    for path in sorted(data_dir.glob('slide_slides_s*.xml')):
        tree = etree.parse(str(path))
        for rec in tree.iter('record'):
            rid = rec.get('id')
            if not rid or rec.get('model') != 'slide.slide':
                continue
            values = {}
            for field in rec.findall('field'):
                name = field.get('name')
                if name not in FIELDS:
                    continue
                # The HTML payload is a CHILD element of <field type="html">,
                # not text: ``field.text`` is only the whitespace before it.
                # Serialise the children back to the string Odoo stores.
                if len(field):
                    values[name] = ''.join(
                        etree.tostring(child, encoding='unicode')
                        for child in field
                    )
                else:
                    values[name] = field.text or ''
            if values:
                yield rid, values


def migrate(cr, version):
    if not version:
        return
    env = api.Environment(cr, SUPERUSER_ID, {})


    updated = 0
    for rid, values in _iter_records():
        slide = env.ref('%s.%s' % (MODULE, rid), raise_if_not_found=False)
        if not slide or slide._name != 'slide.slide':
            _logger.warning('%s: %s not found, skipping', MODULE, rid)
            continue
        slide.write(values)
        updated += 1

    _logger.info(
        '%s 1.1.0: wrote html_content/description onto %d slide(s) -- '
        'screenshots now appear on the installed course.',
        MODULE, updated,
    )
