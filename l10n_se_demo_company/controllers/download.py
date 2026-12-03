# Copyright (C) 2026 Vertel Sverige AB
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl.html).
"""Download the bank statement and the invoice bundle for one quarter.

Two files are served per quarter row in the demo data wizard:

* **camt053** — one file per month inside the quarter, zipped. This is what
  a bank delivers, and it is what ``account_statement_import_camt`` reads.
  The user can unreconcile a quarter and then import the statements by hand
  to practise reconciliation.
* **invoice PDF bundle** — every invoice dated inside the quarter, rendered
  from the move itself and zipped. The names sort chronologically
  (``YYYYMM_<partner>_<move name>.pdf``) so a directory listing is readable.

Both are served from ``/l10n_se_demo_company/download/...`` and require the
user to be logged in — the files contain customer names and amounts.
"""

import base64
import io
import logging
import os
import zipfile

from odoo import http
from odoo.http import content_disposition, request
from odoo.tools.safe_eval import safe_eval

_logger = logging.getLogger(__name__)

# The bank files live in l10n_se_demo_account, not in this module: that is
# where the accounting demo data is generated. Resolving through the module
# path keeps the two in step if the data module is ever renamed again.
FILES_DIR = os.path.join(
    os.path.dirname(os.path.dirname(os.path.dirname(
        os.path.abspath(__file__)))),
    'l10n_se_demo_account', 'data', 'files',
)
CAMT_DIR = os.path.join(FILES_DIR, 'camt053')
PAIN_DIR = os.path.join(FILES_DIR, 'pain001')


def _quarter_bounds(dataset):
    """First and last day of the quarter, as date objects."""
    from datetime import date

    year = int(dataset.year)
    quarter = int(dataset.quarter)
    start = date(year, (quarter - 1) * 3 + 1, 1)
    if quarter == 4:
        end = date(year + 1, 1, 1)
    else:
        end = date(year, quarter * 3 + 1, 1)
    return start, end


def _months_in_quarter(dataset):
    """The ``YYYY-MM`` keys for the quarter, in order."""
    year = int(dataset.year)
    quarter = int(dataset.quarter)
    return [
        '%04d-%02d' % (year, month)
        for month in range((quarter - 1) * 3 + 1, quarter * 3 + 1)
    ]


class DemoDownload(http.Controller):

    def _dataset(self, dataset_id):
        """Fetch the dataset, refusing anything the caller may not read."""
        dataset = request.env['demo.dataset'].browse(int(dataset_id))
        if not dataset.exists():
            raise request.not_found()
        # The records are not access-restricted beyond normal read rights;
        # a portal user must not be able to walk the ids.
        dataset.check_access_rights('read')
        dataset.check_access_rule('read')
        return dataset

    @http.route(
        '/l10n_se_demo_company/download/camt/<int:dataset_id>',
        type='http', auth='user',
    )
    def download_camt(self, dataset_id, **kw):
        """One camt053 file per month, zipped."""
        dataset = self._dataset(dataset_id)
        buffer = io.BytesIO()
        added = 0

        with zipfile.ZipFile(buffer, 'w', zipfile.ZIP_DEFLATED) as archive:
            for month in _months_in_quarter(dataset):
                path = os.path.join(CAMT_DIR, '%s.xml' % month)
                if not os.path.exists(path):
                    continue
                with open(path, 'rb') as handle:
                    archive.writestr('%s.xml' % month, handle.read())
                added += 1

        if not added:
            return request.not_found()

        return request.make_response(
            buffer.getvalue(),
            headers=[
                ('Content-Type', 'application/zip'),
                ('Content-Disposition', content_disposition(
                    'camt053_%s.zip' % dataset.name.lower())),
            ],
        )

    @http.route(
        '/l10n_se_demo_company/download/pain/<int:dataset_id>',
        type='http', auth='user',
    )
    def download_pain(self, dataset_id, **kw):
        """One pain.001 payment file per month, zipped."""
        dataset = self._dataset(dataset_id)
        buffer = io.BytesIO()
        added = 0

        with zipfile.ZipFile(buffer, 'w', zipfile.ZIP_DEFLATED) as archive:
            for month in _months_in_quarter(dataset):
                path = os.path.join(PAIN_DIR, '%s.xml' % month)
                if not os.path.exists(path):
                    continue
                with open(path, 'rb') as handle:
                    archive.writestr('%s.xml' % month, handle.read())
                added += 1

        if not added:
            return request.not_found()

        return request.make_response(
            buffer.getvalue(),
            headers=[
                ('Content-Type', 'application/zip'),
                ('Content-Disposition', content_disposition(
                    'pain001_%s.zip' % dataset.name.lower())),
            ],
        )

    @http.route(
        '/l10n_se_demo_company/download/invoices/<int:dataset_id>',
        type='http', auth='user',
    )
    def download_invoices(self, dataset_id, **kw):
        """Every invoice in the quarter, rendered to PDF and zipped."""
        dataset = self._dataset(dataset_id)
        company = request.env.ref(
            'l10n_se_demo_company.company', raise_if_not_found=False)
        if not company:
            return request.not_found()

        start, end = _quarter_bounds(dataset)
        moves = request.env['account.move'].search([
            ('move_type', 'in',
             ('out_invoice', 'in_invoice', 'out_refund', 'in_refund')),
            ('date', '>=', start),
            ('date', '<', end),
            ('company_id', '=', company.id),
        ], order='date, name')

        if not moves:
            return request.not_found()

        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, 'w', zipfile.ZIP_DEFLATED) as archive:
            for move in moves:
                try:
                    pdf, _mimetype = request.env['ir.actions.report']._render_qweb_pdf(
                        'account.report_invoice', move.ids)
                except Exception:  # noqa: BLE001 — one bad move must not kill the zip
                    _logger.warning(
                        'demo: could not render %s, skipping', move.name,
                        exc_info=True)
                    continue
                if not pdf:
                    continue
                archive.writestr(self._invoice_name(move), pdf)

        return request.make_response(
            buffer.getvalue(),
            headers=[
                ('Content-Type', 'application/zip'),
                ('Content-Disposition', content_disposition(
                    'fakturor_%s.zip' % dataset.name.lower())),
            ],
        )

    @staticmethod
    def _invoice_name(move):
        """``YYYYMM_<partner>_<move name>.pdf`` — sorts chronologically."""
        partner = (move.partner_id.name or 'okand')
        partner = ''.join(
            ch for ch in partner if ch.isalnum() or ch in ' -_'
        ).strip().replace(' ', '_')[:40]
        return '%s_%s_%s.pdf' % (
            move.date.strftime('%Y%m'), partner, move.name.replace('/', '-'))
