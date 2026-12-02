from odoo import models, fields, api, _
from odoo.exceptions import UserError
from datetime import timedelta, datetime
from dateutil.relativedelta import relativedelta
from lxml import etree
import base64
import requests
import logging
_logger = logging.getLogger(__name__)


class account_periodic_compilation(models.Model):
    _name = 'account.periodic.compilation'
    _inherit = 'account.declaration'
    _report_name = 'Periodisk sammanställning'
    _order = 'date desc'
    _description = 'Periodisk sammanställning (EU-försäljningslista)'

    line_ids = fields.One2many(
        comodel_name='account.declaration.line',
        inverse_name='periodic_compilation_id')

    invoice_ids = fields.One2many(
        comodel_name='account.move',
        inverse_name='periodic_compilation_id')

    pc_file = fields.Binary(string=_("Periodic Compilation"), readonly=True)
    pc_file_name = fields.Char(string=_("File Name"), default="periodisk_sammanstallning.xml")

    generated_mis_report_id = fields.Many2one(
        comodel_name='mis.report.instance',
        string=_('MIS Report Instance'),
        ondelete='cascade',
        readonly=True,
        help=_('Legacy: the MIS Builder instance used before the migration. '
             'Readable for historical compilations; never written any more.'),
    )
    generated_report_id = fields.Many2one(
        comodel_name='account.report',
        string=_('Generated Report'),
        ondelete='restrict',
        readonly=True,
        help=_('The account.report this compilation was computed from.'),
    )

    def _invoice_ids_count(self):
        for rec in self:
            rec.invoice_ids_count = len(rec.invoice_ids)
    invoice_ids_count = fields.Integer(compute='_invoice_ids_count')

    def _move_line_ids_count(self):
        for rec in self:
            rec.move_line_ids_count = self.env['account.move.line'].search_count([
                ('move_id.periodic_compilation_id', '=', rec.id),
            ])
    move_line_ids_count = fields.Integer(compute='_move_line_ids_count')

    def _get_linked_moves(self):
        """The moves that belong to this compilation -- one single source.

        Both smart buttons ('Fakturor' and 'Fakturarader') and the per-row
        drill-down derive their records from this method, so the three can
        never disagree about which data the compilation covers.

        A move belongs here only if ``calculate()`` linked it, i.e. it is an
        invoice inside the compilation's own period that carried EU-relevant
        tax (VTEU/FTEU/3FEU or an se_35 drill-down line). Nothing is inferred
        from the period afterwards: an invoice posted into the period after
        the calculation ran is NOT part of the declaration, and must not
        appear in either button.
        """
        self.ensure_one()
        return self.env['account.move'].search([
            ('periodic_compilation_id', '=', self.id),
        ])

    def _get_linked_move_lines(self):
        """All move lines of the compilation's linked moves."""
        self.ensure_one()
        return self.env['account.move.line'].search([
            ('move_id', 'in', self._get_linked_moves().ids),
        ])

    @api.model
    def _calculate_pc_deadline(self, date_stop):
        """Calculate the deadline for Periodisk sammanställning (EU sales list).

        Swedish rules (ML 17 kap):
        - Deadline is the LAST DAY of the month following the period end.
          e.g. January 31 -> February 28, February 28 -> March 31
        - If the deadline falls on a weekend/holiday, next working day.
        """
        from workalendar.europe import Sweden
        cal = Sweden()
        # Last day of the month following the period end:
        # relativedelta(day=31) clips to the actual last day of the month
        deadline = date_stop + relativedelta(months=1, day=31)
        while not cal.is_working_day(deadline):
            deadline += timedelta(days=1)
        return deadline

    @api.onchange('date_start', 'date_stop')
    def _onchange_period_dates(self):
        if self.date_start and self.date_stop:
            self.name = '%s %s - %s' % (self._report_name, self.date_start, self.date_stop)
            self.date = self._calculate_pc_deadline(
                fields.Date.from_string(self.date_stop))

    @api.model
    def _get_pc_report(self):
        """The periodic-compilation account.report.

        Looks the report up by name rather than by xmlid so a customer copy
        (renamed) is still found. Falls back to None, and the caller degrades
        to invoice-only data instead of raising.
        """
        return self.env['account.report'].search([
            ('country_id.code', '=', 'SE'),
            ('name', '=', 'Periodisk sammanställning'),
        ], limit=1)

    @api.model_create_multi
    def create(self, vals_list):
        """Ensure date and name are computed when created from code (cron, batch).
        Also create a MIS report instance for consistent data with VAT report."""
        for vals in vals_list:
            if vals.get('date_start') and vals.get('date_stop'):
                if not vals.get('date'):
                    date_stop = fields.Date.from_string(vals['date_stop'])
                    vals['date'] = fields.Date.to_string(
                        self._calculate_pc_deadline(date_stop))
                if not vals.get('name'):
                    vals['name'] = '%s %s - %s' % (
                        self._report_name, vals['date_start'], vals['date_stop'])
        records = super(account_periodic_compilation, self).create(vals_list)
        # Point the compilation at the account.report it is computed from.
        report = records._get_pc_report()
        if report:
            for record in records:
                record.generated_report_id = report
        return records

    def _get_period_invoices(self):
        domain = [
            ('invoice_date', '>=', self.date_start),
            ('invoice_date', '<=', self.date_stop),
            ('move_type', 'in', ('out_invoice', 'out_refund', 'in_invoice', 'in_refund')),
        ]
        if self.target_move == 'posted':
            domain.append(('state', '=', 'posted'))
        elif self.target_move == 'draft':
            domain.append(('state', '=', 'draft'))
        return self.env['account.move'].search(domain)

    def _get_tax_by_name(self, name):
        return self.env['account.tax'].search([('name', '=', name)], limit=1)

    _EU_SERVICE_TAX_NAMES = ['FTEU']

    def _get_move_lines_for_kpi(self, kpi_name):
        """The account.move.line records behind one periodic-compilation box.

        Asks the report's own drill-down, so the amount shown and the lines
        listed can never disagree. ``kpi_name`` is still a MIS KPI name for
        backward compatibility; it maps onto the report's box code.
        """
        self.ensure_one()
        report = self.env['account.report'].search([
            ('country_id.code', '=', 'SE'),
            ('name', '=', 'Periodisk sammanställning'),
        ], limit=1)
        if not report:
            _logger.warning(
                'Periodic compilation report missing; PC %s gets no lines.',
                self.display_name)
            return self.env['account.move.line']

        code = self.KPI_TO_CODE.get(kpi_name, kpi_name)
        line = report.line_ids.filtered(lambda l: l.code == code)
        if not line:
            _logger.warning(
                'Periodic compilation: no report line with code %s (KPI %s)',
                code, kpi_name)
            return self.env['account.move.line']

        options = {
            'date': {
                'date_from': fields.Date.to_string(self.date_start) if self.date_start else None,
                'date_to': fields.Date.to_string(self.date_stop) if self.date_stop else None,
            },
            'company_ids': [self.company_id.id],
        }
        return report._get_line_drilldown_lines(line, options)

    # MIS KPI name -> report line code. The PC boxes are the same as the VAT
    # report's boxes 35-42, so no separate code space is needed.
    KPI_TO_CODE = {
        'ForsVaruAnnatEg': 'se_35',
        'ForsVaruUtomEg': 'se_36',
        'InkopVaruMellan3p': 'se_37',
        'ForsVaruMellan3p': 'se_38',
        'ForsTjSkskAnnatEg': 'se_39',
        'ForsTjOvrUtomEg': 'se_40',
        'ForsKopareSkskSverige': 'se_41',
        'ForsOvrigt': 'se_42',
    }

    def calculate(self):
        for rec in self:
            if rec.state not in ['draft']:
                raise UserError(_("You cannot calculate in this state, change to draft"))

            rec.line_ids.unlink()
            rec.invoice_ids = [(5,)]

            # --- Part 1: EU goods via the report's drill-down ---
            # The drill-down follows report line se_35, which is fed by the
            # VTEU/VTEU3 tax codes (see BOX_TAXES). It is NOT a filter on
            # accounts 3106/3108: that was the pre-migration behaviour and it
            # also swept up domestic 25 % sales booked on 3106. A manual entry
            # on 3106 without a tax code is therefore not picked up here either
            # -- account.move._post() warns about that case instead.
            goods_move_lines = rec._get_move_lines_for_kpi('ForsVaruAnnatEg')

            # --- Part 2: EU services & goods via invoice iteration ---
            #
            # WHY THIS PART CANNOT BE A REPORT DRILL-DOWN:
            # FTEU (services) and 3FEU (triangulation) are 0 % marker taxes.
            # A 0 % tax produces a tax line whose amount is zero, so selecting
            # on the tax line finds nothing -- there is no amount to find.
            # The box is driven by the *base* line, and the only reliable way
            # to know which base line belongs to a 0 % marker tax is to walk
            # the invoices. That is why this loop exists and must stay.
            #
            # VTEU goods: also iterated here, but only for invoices NOT
            # already captured by the drill-down (3106/3108). The drill-down
            # on ForsVaruAnnatEg captures entries on those accounts, but VTEU
            # on other accounts (e.g. 3001) needs the invoice iteration.
            invoices = rec._get_period_invoices()

            # Build a dict: partner_id -> { goods, services, triangulation }
            partner_amounts = {}

            # Track which moves contributed via MIS (to avoid double-count)
            mis_move_ids = set()

            # Process goods move lines from MIS drilldown
            goods_moves = self.env['account.move']
            for line in goods_move_lines:
                # ``account.move.line`` has no ``commercial_partner_id`` of
                # its own (only ``commercial_partner_country``); the entity
                # lives on the move and on the line's partner.
                buyer = line.move_id.commercial_partner_id \
                    or line.partner_id.commercial_partner_id
                pid = buyer.id
                if not pid:
                    continue
                if pid not in partner_amounts:
                    partner_amounts[pid] = {
                        'goods': 0.0,
                        'services': 0.0,
                        'triangulation': 0.0,
                        'partner': buyer,
                    }
                # credit - debit gives net revenue (credit positive for revenue accounts)
                partner_amounts[pid]['goods'] += line.credit - line.debit
                goods_moves |= line.move_id
                mis_move_ids.add(line.move_id.id)

            # Process VTEU/FTEU/3FEU via invoice lines
            # VTEU goods on invoices already captured by MIS (3106/3108)
            # are SKIPPED here to avoid double-counting.
            contributing_moves = goods_moves
            for invoice in invoices:
                pc_services = 0.0
                pc_triangulation = 0.0
                pc_goods = 0.0

                for line in invoice.invoice_line_ids:
                    tax_names = line.tax_ids.mapped('name')
                    # Use credit - debit (= balance in company currency)
                    # NOT price_subtotal which is in document currency.
                    # The MIS report (crd[3106,3108]) also uses company
                    # currency, so this keeps them consistent.
                    line_amount = line.credit - line.debit
                    # VTEU: only add if this invoice wasn't caught by MIS
                    # (MIS catches 3106/3108 entries; VTEU on other accounts
                    # needs invoice iteration to be found)
                    if 'VTEU' in tax_names and invoice.id not in mis_move_ids:
                        pc_goods += line_amount
                    if '3FEU' in tax_names:
                        pc_triangulation += line_amount
                    if any(tn in self._EU_SERVICE_TAX_NAMES for tn in tax_names):
                        pc_services += line_amount

                total_inv = pc_goods + pc_services + pc_triangulation
                if total_inv == 0.0:
                    continue

                # The buyer is the commercial entity, never the invoice
                # address. Keying on ``invoice.partner_id`` split one buyer
                # across several declaration lines (one per address), which
                # is invalid in the EU sales list: a VAT number may appear
                # only once per period. It also left the lines whose partner
                # was an address with an empty name.
                pid = invoice.commercial_partner_id.id
                if not pid:
                    continue
                if pid not in partner_amounts:
                    partner_amounts[pid] = {
                        'goods': 0.0,
                        'services': 0.0,
                        'triangulation': 0.0,
                        'partner': invoice.commercial_partner_id,
                    }
                partner_amounts[pid]['goods'] += pc_goods
                partner_amounts[pid]['services'] += pc_services
                partner_amounts[pid]['triangulation'] += pc_triangulation

                # Only link this invoice if it had EU-relevant lines
                contributing_moves |= invoice

            # Create declaration lines per partner
            declared_partner_ids = set()
            for pid, vals in partner_amounts.items():
                goods = vals['goods']
                services = vals['services']
                triangulation = vals['triangulation']
                total = goods + services + triangulation
                if total == 0.0:
                    # A buyer whose EU lines net to zero (invoice + credit)
                    # gets no declaration line -- correct, the EU sales list
                    # has nothing to report for them. Their moves must then
                    # not be linked either: a linked move that no line points
                    # at would show up in the smart buttons while being
                    # unreachable from any row.
                    continue
                rec.env['account.declaration.line'].create({
                    'periodic_compilation_id': rec.id,
                    'pc_supplied_goods': goods,
                    'pc_triangulation': triangulation,
                    'pc_services_supplied': services,
                    'partner_id': pid,
                })
                declared_partner_ids.add(pid)

            # Link only contributing moves to this PC
            # (not all invoices in the period — they may be domestic)
            #
            # A move is linked only if a declaration line was actually
            # created for its buyer. The smart buttons read the linked moves,
            # so this keeps them in exact agreement with the rows.
            for move in contributing_moves:
                if move.commercial_partner_id.id not in declared_partner_ids:
                    continue
                move.periodic_compilation_id = rec.id

            rec.state = 'confirmed'
            rec.generate_pc_file()

    def generate_pc_file(self):
        for rec in self:
            rec.pc_file = None
            period_str = fields.Date.from_string(rec.date_start).strftime('%y%m')

            root = etree.Element('eSKDUpload', Version="6.0")
            orgnr = etree.SubElement(root, 'OrgNr')
            orgnr.text = rec.company_id.company_registry or ''

            ps = etree.SubElement(root, 'PeriodiskSammanstallning')
            period = etree.SubElement(ps, 'Period')
            period.text = fields.Date.from_string(rec.date_start).strftime('%Y%m')

            for line in rec.line_ids:
                kopare = etree.SubElement(ps, 'Kopare')
                vat_el = etree.SubElement(kopare, 'VATNr')
                vat_el.text = line.partner_id.vat or ''

                if line.pc_supplied_goods:
                    goods = etree.SubElement(kopare, 'LevereradeVaror')
                    goods.text = str(int(round(line.pc_supplied_goods)))
                if line.pc_triangulation:
                    triang = etree.SubElement(kopare, 'Trepartshandel')
                    triang.text = str(int(round(line.pc_triangulation)))
                if line.pc_services_supplied:
                    services = etree.SubElement(kopare, 'TillhandahallnaTjanster')
                    services.text = str(int(round(line.pc_services_supplied)))

            xml_bytes = etree.tostring(root, pretty_print=True, encoding='ISO-8859-1')
            xml_str = xml_bytes.decode('ISO-8859-1')
            xml_str = xml_str.replace('?>',
                '?>\n<!DOCTYPE eSKDUpload PUBLIC "-//Skatteverket, Sweden//DTD Skatteverket eSKDUpload-DTD Version 6.0//SV" "https://www.skatteverket.se/download/18.3f4496fd14864cc5ac99cb1/1415022101213/eSKDUpload_6p0.dtd">')
            rec.pc_file = base64.b64encode(xml_str.encode('ISO-8859-1'))
            rec.pc_file_name = 'periodisk_sammanstallning_%s.xml' % period_str

    def do_draft(self):
        for rec in self:
            rec.env['account.move'].search([
                ('periodic_compilation_id', '=', rec.id)
            ]).write({'periodic_compilation_id': False})
            rec.line_ids.unlink()
            rec.pc_file = None
            rec.state = 'draft'

    def do_cancel(self):
        for rec in self:
            rec.env['account.move'].search([
                ('periodic_compilation_id', '=', rec.id)
            ]).write({'periodic_compilation_id': False})
            rec.line_ids.unlink()
            rec.state = 'canceled'

    # --- Skatteverket API ---

    def action_send_to_skv(self):
        """Submit periodic compilation (eSKD XML) to Skatteverket via API."""
        self.ensure_one()

        if not self.pc_file:
            self.generate_pc_file()
        if not self.pc_file:
            raise UserError(_(
                "Could not generate periodic compilation file. "
                "Please run 'Calculate' first."))

        company = self.company_id or self.env.company
        url = company._get_skv_api_url('/moms/v2/periodsammandrag')
        access_token = self._get_skv_access_token(company)

        xml_bytes = base64.b64decode(self.pc_file)
        response = self._skv_api_call(url, xml_bytes, access_token=access_token)
        try:
            result = self._handle_skv_response(response, company)
            result['state'] = 'done'
            self.write(result)
        except UserError:
            self.write({
                'skv_api_status': 'error',
                'skv_response': 'HTTP %s: %s' % (response.status_code, response.text[:1000]),
                'skv_submitted_date': fields.Datetime.now(),
            })
            raise

    @api.model
    def _cron_create_periodic_compilation(self):
        """Cron job: create next monthly periodic compilation automatically."""
        last = self.search([], order='date_stop desc', limit=1)
        if last:
            date_start = fields.Date.from_string(last.date_stop) + timedelta(days=1)
        else:
            today = fields.Date.today()
            date_start = today.replace(day=1)

        date_stop = date_start + relativedelta(months=1, days=-1)

        existing = self.search([
            ('date_start', '>=', fields.Date.to_string(date_start)),
            ('date_stop', '<=', fields.Date.to_string(date_stop)),
        ], limit=1)
        if existing:
            return False

        deadline = self._calculate_pc_deadline(date_stop)

        self.create({
            'date_start': fields.Date.to_string(date_start),
            'date_stop': fields.Date.to_string(date_stop),
            'date': fields.Date.to_string(deadline),
        })
        return True

    def action_download_pc_file(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_url',
            'url': '/web/content/%s/%s/pc_file/%s?download=true' % (
                self._name, self.id, self.pc_file_name),
            'target': 'self',
        }

    def action_open_calendar_event(self):
        self.ensure_one()
        if self.event_id:
            return {
                'type': 'ir.actions.act_window',
                'res_model': 'calendar.event',
                'res_id': self.event_id.id,
                'view_mode': 'form',
                'target': 'current',
            }

    def show_invoices(self):
        action = self.env['ir.actions.act_window']._for_xml_id(
            'account.action_move_journal_line')
        action.update({
            'display_name': _('Fakturor'),
            'domain': [('id', 'in', self._get_linked_moves().ids)],
        })
        return action

    def show_invoice_lines(self):
        action = self.env['ir.actions.act_window']._for_xml_id(
            'l10n_se_tax_report.action_invoice_line')
        action.update({
            'display_name': _('Fakturarader'),
            'domain': [('id', 'in', self._get_linked_move_lines().ids)],
            'context': {
                'group_by': ['partner_id'],
            },
        })
        return action


class AccountMove(models.Model):
    _inherit = 'account.move'

    periodic_compilation_id = fields.Many2one(
        comodel_name='account.periodic.compilation')


class AccountMoveLine(models.Model):
    _inherit = 'account.move.line'

    pc_vat = fields.Char(string=_('VAT'), related='move_id.partner_id.vat')


class AccountDeclarationLine(models.Model):
    _inherit = 'account.declaration.line'

    periodic_compilation_id = fields.Many2one(
        comodel_name='account.periodic.compilation')
    partner_id = fields.Many2one(comodel_name='res.partner')
    pc_supplied_goods = fields.Float(
        string=_('Levererade varor'),
        help=_('Value of supplies of goods'))
    pc_triangulation = fields.Float(
        string=_('Triangulering'),
        help=_('Value of a triangulation'))
    pc_services_supplied = fields.Float(
        string=_('Services supplied'),
        help=_('Value of services supplied'))
    pc_purchasers_vat = fields.Char(
        string=_('Skatt / VAT'), related='partner_id.vat')
    # The buyer name must come from the commercial entity, never from the raw
    # ``name`` of the partner on the invoice.
    #
    # An invoice/delivery address (``res.partner.type`` in invoice, delivery,
    # other) carries no name of its own by design: Odoo's
    # ``_get_complete_name()`` composes "Company, Invoice Address" from the
    # parent. Reading ``partner_id.name`` therefore yields an empty string for
    # every invoice addressed to such a contact, while ``partner_id.vat`` is
    # inherited and does show -- the declaration line then prints a VAT number
    # with no buyer name (T/12519).
    pc_name = fields.Char(
        string=_('Name'), related='partner_id.commercial_partner_id.name')

    def show_invoice_lines(self):
        """Show invoice lines for this buyer within the PC period.

        The declaration line is keyed on the *commercial entity*, while an
        invoice may be addressed to one of its addresses (``type`` in
        invoice/delivery/other). Matching ``partner_id`` against the line's
        partner therefore found no moves at all for such an invoice and the
        button opened an empty list. Match on ``commercial_partner_id``
        instead, which is what the declaration line actually represents.

        The rows are taken from the compilation's own linked data -- the
        same set the smart button 'Fakturarader' shows -- and then narrowed to
        this buyer. The button never runs a search of its own: a second
        search is exactly how the two drifted apart.
        """
        action = self.env['ir.actions.act_window']._for_xml_id(
            'l10n_se_tax_report.action_invoice_line')
        if not self.periodic_compilation_id:
            raise UserError(_(
                "Raden tillhör ingen periodisk sammanställning, det finns "
                "inga verifikat att visa."))
        # ``partner_id`` is the commercial entity for new lines, an address
        # for lines calculated before that was fixed -- resolve through
        # ``commercial_partner_id`` so both find the buyer's invoices.
        buyer = self.partner_id.commercial_partner_id
        # Exactly the rows the smart button 'Fakturarader' shows for this
        # buyer -- same linked moves, same move lines, narrowed by partner.
        # No extra search of its own: that is how the button and the smart
        # button drifted apart (T/12519: the button opened an empty list).
        lines = self.periodic_compilation_id._get_linked_move_lines().filtered(
            lambda l, b=buyer: l.partner_id.commercial_partner_id == b)
        if not lines:
            # Nothing to show. Returning the action anyway opened an empty
            # list, which reads as "this buyer has no invoice lines" when the
            # truth is that the compilation has no moves linked at all (for
            # example after a recalculation that failed half-way). Say so.
            raise UserError(_(
                "Inga fakturarader är kopplade till %(buyer)s i den "
                "periodiska sammanställningen. Kör 'Beräkna' igen om "
                "perioden har ändrats.") % {
                    'buyer': buyer.name or buyer.display_name})
        action.update({
            'display_name': _('Fakturarader - %s')
            % (buyer.name or buyer.display_name),
            'domain': [('id', 'in', lines.ids)],
            'context': {
                'group_by': ['partner_id'],
            },
        })
        return action
