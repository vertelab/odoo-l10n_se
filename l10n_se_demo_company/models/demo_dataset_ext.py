# Copyright (C) 2026 Vertel Sverige AB
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl.html).
"""Persistent demo-data control panel.

The old ``demo.data.wizard`` was a TransientModel: the list vanished when the
dialog closed, and every row was rebuilt on open. This replaces it with a
persistent ``demo.dataset`` list view where each quarter is a real record
carrying its own status.

Each row shows:

* **Accounting status** — the ``state`` of the dataset for ``source='account'``.
* **Payroll status** — the ``state`` for ``source='payroll'``, only when
  ``l10n_se_payroll_demo`` is installed.
* **Load** button — loads the next quarter for that source.
* **Unreconcile** icon — drops payments and reconciliation so the quarter can
  be matched by hand.
* **camt/pain** icon — downloads the bank statements for the quarter.
* **Invoice PDF** icon — downloads every invoice in the quarter as PDFs.

The bank and invoice downloads live in ``controllers/download.py``.
"""

import logging

from odoo import api, fields, models, _

_logger = logging.getLogger(__name__)


class DemoDataset(models.Model):
    _inherit = 'demo.dataset'

    # ------------------------------------------------------------------
    # Status per source, shown side by side in one row
    # ------------------------------------------------------------------

    accounting_state = fields.Selection(
        [('empty', 'Not loaded'), ('loaded', 'Loaded'),
         ('unreconciled', 'Unreconciled')],
        compute='_compute_source_states',
        string=_('Accounting'),
        help=_('Status of the accounting data for this quarter.'),
    )
    payroll_state = fields.Selection(
        [('empty', 'Not loaded'), ('loaded', 'Loaded'),
         ('unreconciled', 'Unreconciled')],
        compute='_compute_source_states',
        string=_('Payroll'),
        help=_('Status of the payroll data for this quarter. Only shown when '
             'the payroll demo module is installed.'),
    )
    has_payroll = fields.Boolean(
        compute='_compute_source_states',
        help=_('True when l10n_se_payroll_demo is installed.'),
    )

    camt_url = fields.Char(
        compute='_compute_download_urls',
        help=_('Bank statements (camt053) for this quarter, one file per month.'),
    )
    pain_url = fields.Char(
        compute='_compute_download_urls',
        help=_('Payment instructions (pain.001) for this quarter.'),
    )
    invoice_url = fields.Char(
        compute='_compute_download_urls',
        help=_('Every invoice in this quarter as PDFs, zipped.'),
    )

    @api.depends('source', 'state')
    def _compute_source_states(self):
        """Look up the sibling row for each source.

        The datasets are one row per (source, quarter). A row for
        ``source='account'`` shows its own state as accounting, and finds the
        payroll row with the same sequence to show that state.
        """
        payroll_installed = bool(
            self.env['ir.module.module'].sudo().search_count([
                ('name', '=', 'l10n_se_payroll_demo'),
                ('state', '=', 'installed'),
            ])
        )
        Dataset = self.env['demo.dataset'].sudo()
        for rec in self:
            sibling = Dataset.search([
                ('sequence', '=', rec.sequence),
                ('source', '!=', rec.source),
            ], limit=1)

            if rec.source == 'account':
                rec.accounting_state = rec.state
                rec.payroll_state = sibling.state if sibling else 'empty'
            else:
                rec.payroll_state = rec.state
                rec.accounting_state = sibling.state if sibling else 'empty'

            rec.has_payroll = payroll_installed

    @api.depends('name', 'source')
    def _compute_download_urls(self):
        """Set a download URL only when the material behind it exists.

        The list view hides the button when the field is False, so the
        button is only shown when a click will actually serve a file:
        camt/pain when the quarter has ISO 20022 files on disk, the
        invoice bundle when the quarter has invoices in the database.
        Same rule as the wizard line (demo.data.wizard.line).
        """
        base = '/l10n_se_demo_company/download'
        for rec in self:
            if not rec.id or rec.source != 'account':
                rec.camt_url = False
                rec.pain_url = False
                rec.invoice_url = False
                continue
            has_files = rec.has_iso20022_files()
            rec.camt_url = '%s/camt/%s' % (base, rec.id) if has_files else False
            rec.pain_url = '%s/pain/%s' % (base, rec.id) if has_files else False
            rec.invoice_url = (
                '%s/invoices/%s' % (base, rec.id)
                if rec._count_invoices_in_quarter() else False)

    # ------------------------------------------------------------------
    # Row actions
    # ------------------------------------------------------------------

    def action_load_this(self):
        """Load this exact quarter (no date needed — the row knows it)."""
        self.ensure_one()
        self.action_load()
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'message': '%s: %s' % (self.name, self.state),
                'type': 'success',
                'next': {'type': 'ir.actions.act_window_close'},
            },
        }

    def action_unreconcile_this(self):
        """Drop payments and reconciliation for this quarter."""
        self.ensure_one()
        self.action_unreconcile()
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'message': '%s is now unreconciled.' % self.name,
                'type': 'success',
                'next': {'type': 'ir.actions.act_window_close'},
            },
        }

    # ------------------------------------------------------------------
    # Bulk actions on the selected rows (the gear menu)
    # ------------------------------------------------------------------
    #
    # The per-row buttons handle one quarter. These two handle whatever is
    # ticked in the list. They are exposed as ir.actions.server records so
    # they appear in the list's Action menu without any client-side code.

    def action_load_selected(self):
        """Load every ticked quarter. Skips the ones already loaded.

        Accounting and payroll rows are both handled: the tick is on the
        row, and the row knows its own source. A payroll row that has no
        loader yet is reported, not silently skipped.
        """
        loaded, skipped = [], []
        for rec in self:
            if rec.state != 'empty':
                skipped.append(rec.name)
                continue
            try:
                rec.action_load()
                loaded.append('%s/%s' % (rec.source, rec.name))
            except Exception as exc:  # noqa: BLE001 - one row must not stop the rest
                skipped.append('%s/%s (%s)' % (rec.source, rec.name, exc))
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'title': _('Demo data'),
                'message': _('Loaded: %(loaded)s. Skipped: %(skipped)s.',
                             loaded=', '.join(loaded) or _('none'),
                             skipped=', '.join(skipped) or _('none')),
                'type': 'success' if loaded else 'warning',
                'sticky': bool(skipped),
                'next': {'type': 'ir.actions.act_window_close'},
            },
        }

    def action_unreconcile_selected(self):
        """Drop payments and reconciliation for every ticked quarter."""
        done, skipped = [], []
        for rec in self:
            if rec.state != 'loaded':
                skipped.append(rec.name)
                continue
            try:
                rec.action_unreconcile()
                done.append('%s/%s' % (rec.source, rec.name))
            except Exception as exc:  # noqa: BLE001
                skipped.append('%s/%s (%s)' % (rec.source, rec.name, exc))
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'title': _('Demo data'),
                'message': _('Unreconciled: %(done)s. Skipped: %(skipped)s.',
                             done=', '.join(done) or _('none'),
                             skipped=', '.join(skipped) or _('none')),
                'type': 'success' if done else 'warning',
                'sticky': bool(skipped),
                'next': {'type': 'ir.actions.act_window_close'},
            },
        }

    def action_reconcile_selected(self):
        """Reconcile every ticked quarter that is unreconciled."""
        done, skipped = [], []
        for rec in self:
            if rec.state != 'unreconciled':
                skipped.append(rec.name)
                continue
            try:
                rec.action_reconcile()
                done.append('%s/%s' % (rec.source, rec.name))
            except Exception as exc:  # noqa: BLE001
                skipped.append('%s/%s (%s)' % (rec.source, rec.name, exc))
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'title': _('Demo data'),
                'message': _('Reconciled: %(done)s. Skipped: %(skipped)s.',
                             done=', '.join(done) or _('none'),
                             skipped=', '.join(skipped) or _('none')),
                'type': 'success' if done else 'warning',
                'sticky': bool(skipped),
                'next': {'type': 'ir.actions.act_window_close'},
            },
        }

    def action_download_camt(self):
        self.ensure_one()
        return {'type': 'ir.actions.act_url', 'url': self.camt_url,
                'target': 'new'}

    def action_download_pain(self):
        self.ensure_one()
        return {'type': 'ir.actions.act_url', 'url': self.pain_url,
                'target': 'new'}

    def action_download_invoices(self):
        self.ensure_one()
        return {'type': 'ir.actions.act_url', 'url': self.invoice_url,
                'target': 'new'}
