"""Demo data wizard: load, remove and reconcile quarters.

The wizard is a thin layer over demo.dataset. Everything it does is also
available as a plain method on the model, so an AI agent can call it
without the web interface:

    env['demo.dataset'].action_load_by_name('2026Q2')
    env['demo.dataset'].action_remove_by_name('2026Q2')
    env['demo.dataset'].action_unreconcile_by_name('2026Q2')
    env['demo.dataset'].action_check_divergence()

The wizard adds what the model cannot know: which quarter is next, what a
removal would take with it, and a preview before anything destructive.
"""
import logging

from odoo import _, api, fields, models
from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)

SOURCES = [
    ('account', 'Accounting'),
    ('payroll', 'Payroll'),
]


class DemoDataWizard(models.TransientModel):
    _name = 'demo.data.wizard'
    _description = 'Demo data'

    source = fields.Selection(
        SOURCES, required=True, default='account',
        help=_('Which demo source to act on. Both are loaded through the '
             'same sequence rule.'),
    )
    loaded_through = fields.Char(
        compute='_compute_status', readonly=True,
        help=_('The last quarter loaded for this source.'),
    )
    next_quarter = fields.Char(
        compute='_compute_status', readonly=True,
        help=_('The quarter that may be loaded next.'),
    )
    divergence = fields.Char(
        compute='_compute_status', readonly=True,
        help=_('Set when the sources are loaded to different points.'),
    )
    demo_company = fields.Char(
        string=_('Demo company'),
        compute='_compute_status',
        help=_('The company the demo data is written to. The loader always '
             'writes there, never to the company you are currently in.'),
    )
    current_company = fields.Char(
        string=_('Your current company'),
        compute='_compute_status',
    )
    company_mismatch = fields.Boolean(
        string=_('Wrong company'),
        compute='_compute_status',
        help=_('Set when the active company differs from the demo company.'),
    )
    company_warning = fields.Char(
        compute='_compute_status',
    )
    line_ids = fields.One2many(
        'demo.data.wizard.line', 'wizard_id',
        compute='_compute_lines', readonly=False,
        help=_('Every quarter, both sources. Computed: the rows are '
             'transient and rebuilt on each open.'),
    )
    account_line_ids = fields.One2many(
        'demo.data.wizard.line', 'wizard_id',
        compute='_compute_lines', readonly=False,
        help=_('The accounting quarters, for the left column.'),
    )
    payroll_line_ids = fields.One2many(
        'demo.data.wizard.line', 'wizard_id',
        compute='_compute_lines', readonly=False,
        help=_('The payroll quarters, for the right column.'),
    )
    action = fields.Selection(
        [('load', 'Load quarter'),
         ('remove', 'Remove selected quarter'),
         ('unreconcile', 'Make selected quarter unreconciled'),
         ('reconcile', 'Reconcile selected quarter')],
        required=True, default='load',
    )
    quarter = fields.Many2one(
        'demo.dataset', string=_('Quarter'),
        domain="[('source', '=', source)]",
        required=True,
        help=_('The quarter to act on. Any quarter may be loaded, in any '
             'order — the datasets are independent.'),
    )
    load_account = fields.Boolean(
        string=_('Load accounting'),
        default=True,
        help=_('Tick to load every accounting quarter that is not loaded '
             'yet. Untick to leave accounting alone.'),
    )
    load_payroll = fields.Boolean(
        string=_('Load payroll'),
        default=True,
        help=_('Tick to load every payroll quarter that is not loaded yet. '
             'Untick to leave payroll alone.'),
    )
    confirm_remove = fields.Boolean(
        string=_('I understand that higher quarters are removed too'),
        help=_('Removing a quarter also removes every higher quarter for '
             'the same source. The list below shows what goes.'),
    )
    removal_preview = fields.Text(
        compute='_compute_status', readonly=True,
    )

    @api.depends('source', 'quarter')
    def _compute_status(self):
        Dataset = self.env['demo.dataset']
        for wizard in self:
            # Demo data is ALWAYS written to the demo company, resolved by
            # xmlid inside the loader -- never to self.env.company. Say which
            # company that is, and warn when the active one differs: the load
            # still succeeds, but the result stays invisible until the user
            # switches company.
            demo_co = self.env.ref('l10n_se_demo_company.company',
                                   raise_if_not_found=False)
            active_co = self.env.company
            wizard.demo_company = demo_co.display_name if demo_co else False
            wizard.current_company = active_co.display_name
            wizard.company_mismatch = bool(demo_co and active_co != demo_co)
            if not demo_co:
                wizard.company_warning = _(
                    'The demo company is missing. Install l10n_se_demo_company.')
            elif wizard.company_mismatch:
                wizard.company_warning = _(
                    'Demo data belongs to %(demo)s, but you are in %(active)s. '
                    'Loading still writes to %(demo)s -- switch company to '
                    'see the result.',
                    demo=demo_co.display_name,
                    active=active_co.display_name)
            else:
                wizard.company_warning = False
            loaded = Dataset.search([
                ('source', '=', wizard.source),
                ('state', '!=', 'empty'),
            ], order='sequence desc', limit=1)
            wizard.loaded_through = loaded.name if loaded else _('nothing')
            nxt = Dataset.search([
                ('source', '=', wizard.source),
                ('state', '=', 'empty'),
            ], order='sequence', limit=1)
            wizard.next_quarter = nxt.name if nxt else _('none left')

            marks = Dataset._detect_divergence()
            if marks:
                wizard.divergence = ', '.join(
                    f'{src}: {Dataset.search([("source", "=", src), ("sequence", "=", seq)], limit=1).name}'
                    for src, seq in marks.items())
            else:
                wizard.divergence = False

            if wizard.quarter and wizard.quarter.state != 'empty':
                doomed = Dataset.search([
                    ('source', '=', wizard.source),
                    ('sequence', '>=', wizard.quarter.sequence),
                    ('state', '!=', 'empty'),
                ], order='sequence desc')
                wizard.removal_preview = _(
                    'Removing %(name)s also removes: %(list)s',
                    name=wizard.quarter.name,
                    list=', '.join(doomed.mapped('name')) or _('nothing'),
                )
            else:
                wizard.removal_preview = False

    @api.depends()
    def _compute_lines(self):
        """Fill the quarter list for the selected source.

        The rows are transient and mirror `demo.dataset`; they are rebuilt
        every time the wizard opens or `source` changes. Without the
        `compute=` on the field this method never ran, so the list was
        always empty even when every quarter was loaded.
        """
        Dataset = self.env['demo.dataset']
        for wizard in self:
            rows = Dataset.search([], order='source, sequence')
            commands = [(5, 0, 0)] + [
                (0, 0, {
                    'dataset_id': row.id,
                    'name': row.name,
                    'state': row.state,
                    'kind': row.kind,
                    'loaded_at': row.loaded_at,
                })
                for row in rows
            ]
            wizard.line_ids = commands
            wizard.account_line_ids = commands
            wizard.payroll_line_ids = commands

    @api.model
    # `default_get` rensade tidigare `line_ids` till [] for att wizarden
    # skulle oppnas tom. Det var rimligt nar listan skulle fyllas av en
    # knapp -- men nu ar `line_ids` ett compute-falt, och en tom lista i
    # default_get skriver OVER computed varde: wizarden visade alltid noll
    # rader, aven nar alla kvartal var laddade.
    #
    # Faltet ar transienta visningsrader som byggs om vid varje oppning, sa
    # det finns inget att rensa. Metoden ar borttagen med flit.

    def action_load_selected(self):
        """Load every not-yet-loaded quarter for the ticked sources.

        This is the "Ladda bokföring" / "Ladda löner" action: one click
        fills the demo up to the last quarter, for the sources the user
        ticked. Order does not matter -- the datasets are independent.
        """
        self.ensure_one()
        Dataset = self.env['demo.dataset']
        sources = []
        if self.load_account:
            sources.append('account')
        if self.load_payroll:
            sources.append('payroll')
        if not sources:
            raise UserError(_(
                'Tick at least one source: accounting or payroll.'))

        loaded = []
        for source in sources:
            todo = Dataset.search([
                ('source', '=', source),
                ('state', '=', 'empty'),
            ], order='sequence')
            for ds in todo:
                ds.action_load()
                loaded.append(ds.name)
        if not loaded:
            raise UserError(_('Everything is already loaded.'))
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'title': _('Demo data'),
                'message': _('Loaded %(list)s.', list=', '.join(loaded)),
                'type': 'success',
                'sticky': False,
            },
        }

    def action_run(self):
        """Run the selected action. Returns a notification."""
        self.ensure_one()
        Dataset = self.env['demo.dataset']
        if self.action == 'load':
            if not self.quarter:
                raise UserError(_('Select the quarter to load.'))
            self.quarter.action_load()
            message = _('Loaded %(name)s.', name=self.quarter.name)
        elif self.action == 'remove':
            if not self.quarter:
                raise UserError(_('Select the quarter to remove.'))
            if not self.confirm_remove:
                raise UserError(_(
                    'Tick the confirmation box. Removing %(name)s also '
                    'removes every higher quarter.',
                    name=self.quarter.name))
            names = Dataset.search([
                ('source', '=', self.source),
                ('sequence', '>=', self.quarter.sequence),
                ('state', '!=', 'empty'),
            ], order='sequence desc').mapped('name')
            self.quarter.action_remove()
            message = _('Removed %(list)s.', list=', '.join(names))
        elif self.action == 'unreconcile':
            if not self.quarter:
                raise UserError(_('Select the quarter to unreconcile.'))
            self.quarter.action_unreconcile()
            message = _('%(name)s is now unreconciled.',
                        name=self.quarter.name)
        else:
            if not self.quarter:
                raise UserError(_('Select the quarter to reconcile.'))
            self.quarter.action_reconcile()
            message = _('%(name)s is reconciled again.',
                        name=self.quarter.name)
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {'message': message, 'type': 'success',
                       'next': {'type': 'ir.actions.act_window_close'}},
        }


class DemoDataWizardLine(models.TransientModel):
    _name = 'demo.data.wizard.line'
    _description = 'Demo data quarter'
    _order = 'source, dataset_id'

    wizard_id = fields.Many2one('demo.data.wizard', required=True,
                                ondelete='cascade')
    dataset_id = fields.Many2one('demo.dataset', required=True)
    source = fields.Selection(
        [('account', 'Accounting'), ('payroll', 'Payroll')],
        related='dataset_id.source', readonly=True, store=False,
    )
    name = fields.Char(readonly=True)
    state = fields.Selection(
        [('empty', 'Not loaded'), ('loaded', 'Loaded'),
         ('unreconciled', 'Unreconciled')],
        readonly=True,
    )
    kind = fields.Selection(
        [('reconciled', 'Reconciled'), ('unreconciled', 'Unreconciled'),
         ('future', 'Future')],
        readonly=True,
    )
    loaded_at = fields.Datetime(readonly=True)
    has_files = fields.Boolean(
        compute='_compute_has_files',
        help=_('Set when this quarter has ISO 20022 files on disk. Only '
             '2026Q2..2026Q4 carry bank files; the other quarters are '
             'reconciled without them.'),
    )
    has_invoices = fields.Boolean(
        compute='_compute_has_invoices',
        help=_('Set when the quarter is loaded and has invoices in the '
             'database. An unloaded quarter has none, so the invoice '
             'button stays hidden until the data is in.'),
    )
    camt_url = fields.Char(
        compute='_compute_download_urls',
        help=_('Download the bank statements (camt053, one file per month) '
             'for this quarter.'),
    )
    pain_url = fields.Char(
        compute='_compute_download_urls',
        help=_('Download the payment files (pain.001, one file per month) '
             'for this quarter.'),
    )
    invoice_url = fields.Char(
        compute='_compute_download_urls',
        help=_('Download every invoice in this quarter as PDFs, zipped. '
             'The names sort chronologically: YYYYMM_<partner>_<number>.pdf'),
    )

    @api.depends('dataset_id')
    def _compute_has_files(self):
        for line in self:
            line.has_files = bool(
                line.dataset_id and line.dataset_id.has_iso20022_files())

    @api.depends('dataset_id', 'state')
    def _compute_has_invoices(self):
        """True only when this quarter is loaded and has invoices."""
        for line in self:
            if not line.dataset_id or line.state == 'empty':
                line.has_invoices = False
                continue
            line.has_invoices = bool(
                line.dataset_id._count_invoices_in_quarter())

    @api.depends('dataset_id')
    def _compute_download_urls(self):
        for line in self:
            if not line.dataset_id:
                line.camt_url = False
                line.pain_url = False
                line.invoice_url = False
                continue
            base = '/l10n_se_demo_company/download'
            did = line.dataset_id.id
            has = line.dataset_id.has_iso20022_files()
            line.camt_url = '%s/camt/%s' % (base, did) if has else False
            line.pain_url = '%s/pain/%s' % (base, did) if has else False
            # The invoice bundle is rendered from the moves in the
            # database, so it only exists once the quarter is loaded.
            line.invoice_url = (
                '%s/invoices/%s' % (base, did)
                if line.dataset_id._count_invoices_in_quarter() else False)

    def action_load_line(self):
        """Load this single quarter. Any order is allowed."""
        self.ensure_one()
        self.dataset_id.action_load()
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'title': _('Demo data'),
                'message': _('Loaded %(name)s.', name=self.dataset_id.name),
                'type': 'success',
                'sticky': False,
            },
        }

    def _open(self, url):
        self.ensure_one()
        return {'type': 'ir.actions.act_url', 'url': url, 'target': 'new'}

    def _require(self, url, what):
        """Refuse to open a download that has no material behind it."""
        if not url:
            raise UserError(_(
                'There is no %(what)s for %(name)s. The demo only carries '
                'bank files for 2026Q2..2026Q4.',
                what=what, name=self.dataset_id.name))
        return url

    def action_download_camt(self):
        """Open the camt053 zip for this quarter in a new tab."""
        return self._open(self._require(
            self.camt_url, _('bank statement')))

    def action_download_pain(self):
        """Open the pain.001 zip for this quarter in a new tab."""
        return self._open(self._require(
            self.pain_url, _('payment file')))

    def action_download_invoices(self):
        """Open the invoice PDF zip for this quarter in a new tab."""
        return self._open(self._require(
            self.invoice_url, _('invoice bundle')))
