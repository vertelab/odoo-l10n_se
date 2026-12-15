# -*- coding: utf-8 -*-
import re
import unicodedata

from odoo import models, fields, api, _
from odoo.exceptions import RedirectWarning, UserError
from odoo import http
import base64
from datetime import datetime
import odoo

import logging

_logger = logging.getLogger(__name__)


class account_sie_serie_to_journal(models.TransientModel):
    _name = 'account.sie.serie.to.journal'
    _description = 'SIE Serie to Journal'

    name = fields.Char(string=_("Serie"))
    journal_id = fields.Many2one(comodel_name="account.journal", string=_("Journal"),
                                 help=_("Used to set journal based on Serie of #VER"), )
    sie_export = fields.Many2one(comodel_name="account.sie")


class account_sie_account(models.TransientModel):
    _name = 'account.sie.account'
    _description = 'SIE Import New Account Line'

    @api.model
    def default_user_type(self):
        # ~ return self.env.ref('account.data_account_type_asset')
        # data_account_type_current_assets
        # data_account_type_fixed_assets
        return "asset_fixed"

    wizard_id = fields.Many2one(comodel_name='account.sie', string=_('Wizard'))
    checked = fields.Boolean(string=_(''))
    reconcile = fields.Boolean(string=_(''))
    name = fields.Char(string=_('Name'), required=True)
    code = fields.Char(string=_('Code'), size=64, required=True)

    account_type = fields.Selection(
        selection=[
            ("asset_receivable", "Receivable"),
            ("asset_cash", "Bank and Cash"),
            ("asset_current", "Current Assets"),
            ("asset_non_current", "Non-current Assets"),
            ("asset_prepayments", "Prepayments"),
            ("asset_fixed", "Fixed Assets"),
            ("liability_payable", "Payable"),
            ("liability_credit_card", "Credit Card"),
            ("liability_current", "Current Liabilities"),
            ("liability_non_current", "Non-current Liabilities"),
            ("equity", "Equity"),
            ("equity_unaffected", "Current Year Earnings"),
            ("income", "Income"),
            ("income_other", "Other Income"),
            ("expense", "Expenses"),
            ("expense_depreciation", "Depreciation"),
            ("expense_direct_cost", "Cost of Revenue"),
            ("off_balance", "Off-Balance Sheet"),
        ],
        string=_("Type"),
        required=True,
        default="asset_fixed",
    )

    # Odoo 18 removed account.account.type, so there is no "view" accounts to
    # pick as a parent. The field is kept (the list view references it) but is
    # no longer written to root_id, which is computed from the code.
    parent_id = fields.Many2one(comodel_name='account.account', string=_('Parent'))

class account_sie(models.TransientModel):
    _name = 'account.sie'
    _description = 'SIE Import Wizard'

    ####
    include_transactions = fields.Boolean('Include Transactions')
    include_ib = fields.Boolean("Include Incoming Balans")
    
    sie_type = fields.Selection([('4i','Typ 4i Endast Verifikationsposter'),('4e','Typ 4 Transaktioner')],string=_('Sie Type'), default='4i')

    # ~ include_ub = fields.Boolean("Include Outgoing Balans")
    # ~ include_res = fields.Boolean("Include Res Balans")

    def _get_default_current_fiscalyear(self):
        # Ported 2026-10-30: account.fiscalyear -> account.fiscal.year
        # (date_start/date_stop -> date_from/date_to).
        return self.env['account.fiscal.year'].search(
            [('date_from', '<=', fields.Date.today()), ('date_to', '>=', fields.Date.today()),
             ('company_id', '=', self.env.company.id)], limit=1)

    def _set_period_fiscal_domain(self):
        return [('company_id', '=', self.env.company.id)]

    def _set_account_domain(self):
        return [('company_ids', 'in', [self.env.company.id])]

    @api.onchange("fiscalyear_ids")
    def _onchange_fiscalyear_ids(self):
        """Drop periods outside the newly chosen fiscal year.

        The domain narrows the picker, but a value already selected survives
        a change of fiscal year. Clearing the mismatch here keeps the export
        from silently spanning two years.
        """
        if not self.fiscalyear_ids:
            return
        keep = self.period_ids.filtered(
            lambda period: period.fiscalyear_id == self.fiscalyear_ids)
        if keep != self.period_ids:
            self.period_ids = keep

    current_transaction_year = fields.Many2one(comodel_name="account.fiscal.year", string=_("Current Fiscal Year"),
                                               help=_("Posts are relative to this year"),
                                               domain=_set_period_fiscal_domain,
                                               default=_get_default_current_fiscalyear)

    fiscalyear_4e_ids = fields.Many2many(comodel_name="account.fiscal.year",
                                         string=_("Fiscal years for #IB/#UB/#RES"),
                                         domain=_set_period_fiscal_domain)
    #### 

    use_date_interval = fields.Boolean(
        string=_("Use Date Interval"),
        help=_("Filter on a date range instead of a fiscal year and its "
               "periods. When ticked, date_start/date_stop apply and the "
               "fiscal year and period fields are hidden."),
    )
    date_start = fields.Date(string=_("Date interval"))
    date_stop = fields.Date(string=_("Stop Date"))
    period_ids = fields.Many2many(
        comodel_name="account.period",
        string=_("Periods"),
        domain="[('company_id', '=', company_id), "
               "('fiscalyear_id', '=', fiscalyear_ids)]",
        help=_("Only periods of the selected fiscal year. Without a fiscal "
               "year the picker is empty, so a period from another year "
               "cannot widen the export by accident."),
    )

    fiscalyear_ids = fields.Many2one(comodel_name="account.fiscal.year", string=_("Fiscal Year"),
                                     help=_("Moves in this fiscal years"), domain=_set_period_fiscal_domain)
    journal_ids = fields.Many2many(comodel_name="account.journal", string=_("Journal"),
                                   help=_("Moves with this type of journals"))
    partner_ids = fields.Many2many(comodel_name="res.partner", string=_("Partner"), help=_("Moves tied to these partners"),
                                   domain=_set_period_fiscal_domain)
    account_ids = fields.Many2many(comodel_name="account.account", string=_("Account"), domain=_set_account_domain)



    account_line_ids = fields.One2many(comodel_name='account.sie.account', inverse_name='wizard_id',
                                       string=_('New Accounts'))
    state = fields.Selection([('choose', 'choose'), ('get', 'get'), ], default="choose")
    date_field_to_use = fields.Selection(selection=[('go_by_period', 'Go by Period'), ('go_by_date', 'Go by Date'), ],
                                         string=_("Filter On Period or Date"), default="go_by_period")
    data = fields.Binary('File')
    filename = fields.Char(string=_('Filename'))
    show_account_lines = fields.Boolean(string=_('Show Account Lines'))
    move_journal_id = fields.Many2one(comodel_name="account.journal", string=_("Journal"),
                                      help=_("All imported account.moves will get this journal"),
                                      domain=_set_period_fiscal_domain)
                                      
    create_balance_posts = fields.Boolean()
    balance_journal_id = fields.Many2one(comodel_name="account.journal", string=_("Balance Post Journal"),
                                      help=_("All imported account.moves will get this journal"),
                                      domain=_set_period_fiscal_domain)
                                      
    company_id = fields.Many2one('res.company', default=lambda self: self.env.user.company_id.id)
    serie_to_journal_ids = fields.One2many('account.sie.serie.to.journal', 'sie_export', string=_('Series to Journal'),compute='_compute_serie_to_journal_ids', store=True, readonly=False)
    
    @api.model_create_multi
    def create(self, vals_list):
        wizard = super().create(vals_list)
        wizard._compute_serie_to_journal_ids()
        return wizard
        
    @api.depends('company_id')
    def _compute_serie_to_journal_ids(self):
            related_series = self.env['serie.to.journal'].search([
                ('journal_id.company_id', '=', self.company_id.id)
            ])
            _logger.warning(f"{self.company_id.id=}")
            _logger.warning(f"{related_series=}")
            vals = []
            for series in related_series:
                val = (0,0,{
                "name":series.name,
                "journal_id":series.journal_id.id,
                "sie_export":self.id,
                })
                vals.append(val)
            self.serie_to_journal_ids = vals
    
    #company_id = fields.Many2one('res.company')
    accounts_type = fields.Selection(
        selection=[
            ("asset_receivable", "Receivable"),
            ("asset_cash", "Bank and Cash"),
            ("asset_current", "Current Assets"),
            ("asset_non_current", "Non-current Assets"),
            ("asset_prepayments", "Prepayments"),
            ("asset_fixed", "Fixed Assets"),
            ("liability_payable", "Payable"),
            ("liability_credit_card", "Credit Card"),
            ("liability_current", "Current Liabilities"),
            ("liability_non_current", "Non-current Liabilities"),
            ("equity", "Equity"),
            ("equity_unaffected", "Current Year Earnings"),
            ("income", "Income"),
            ("income_other", "Other Income"),
            ("expense", "Expenses"),
            ("expense_depreciation", "Depreciation"),
            ("expense_direct_cost", "Cost of Revenue"),
            ("off_balance", "Off-Balance Sheet"),
        ],
        string=_("Type"),
        required=True,
        default="asset_fixed",
    )


    def _get_rar_code(self, fiscalyear):
        # Ported 2026-10-30: account.fiscalyear -> account.fiscal.year.
        all_fiscal_years = self.env['account.fiscal.year'].search([('company_id', '=', self.env.company.id)],
                                                                  order='date_from ASC')
        current_fiscalyear_index = next(
            (index for index, fy in enumerate(all_fiscal_years) if fy.id == self.current_transaction_year.id), 0)
            
            
        fy_index = next(
            (index for index, fy in enumerate(all_fiscal_years) if fy.id == fiscalyear.id), 0)        
        rar_code = fy_index - current_fiscalyear_index 
        return rar_code
        
    def _data(self):
        self.sie_file = self.data

    sie_file = fields.Binary(compute='_data')

    @api.model
    def cleanse_with_fire(self, data):
        data = base64.decodebytes(data or '').decode('cp437')
        #data = base64.decodestring(data or '').decode('cp437')
        text_list = []
        # Clean away empty lines and carriage return. Ceterum censeo Bill Gates esse delendam.
        for line in data.split('\n'):
            # ~ _logger.warning(f"before {line=}")
            line = line.strip()
            # ~ _logger.warning(f"after {line=}")
            if line:
                text_list.append(line)
        # ~ _logger.warning(f"{text_list=}")
        data = self.read_file(text_list)
        # ~ _logger.warning(data)
        return data
        
    def check_missing_series(self,series):
        missing = []
        for serie in series:
            if len(self.env['account.sie.serie.to.journal'].search([('name', '=', serie),('sie_export','=',self.id)])) == 0:
                missing.append(serie)
        return list(set(missing))

    def check_import_file(self, data=None):
        self.ensure_one()
        if data or self.data:  # IMPORT TRIGGERED
            checked = True
            data = data or self.cleanse_with_fire(self.data)
            _logger.warning("check missing account")
            used_accounts, used_series = self._import_accounts_series(data)
            missing_accounts = self.env['account.account'].check_missing_accounts(used_accounts)
            
            #If journal is set then we dont care about the series
            missing_series = []
            if not self.move_journal_id:
               missing_series = self.check_missing_series(used_series)
            if missing_series:
               checked = False
               
            
            if len(missing_accounts) > 0:
                checked = False
            if len(missing_series) > 0:
                checked = False
            missing_periods = self._check_periods(data)
           
            return checked, missing_accounts, missing_series, missing_periods

    def create_accounts(self):
        self.ensure_one()
        for line in self.account_line_ids:
            _logger.warning(f"create accounts {line=}")
            self.env['account.account'].create({
                #'company_ids': (4, self.env.company.id, 0),
                'name': line.name,
                'code': line.code,
                'account_type': line.account_type,
                # 'user_type_id': line.user_type.id,
                # root_id is computed from the code in Odoo 18 -- writing it
                # raises "Invalid field account.account.root_id in leaf".
                'reconcile': line.reconcile,
            })
        self.account_line_ids = None
        self.show_account_lines = False

    @api.model
    def read_line(self, line, i=0):
        # TRANS 2013 {} 15887 "" "" 0
        res = []
        field = ''
        citation = False
        escaped = False
        while i < len(line):
            if escaped:
                field += line[i]
                escaped = False
            elif line[i] == '\\':
                escaped = True
            else:
                if citation:
                    if line[i] == '"':
                        citation = False
                        if field == '' and "#TRANS" in line:
                            # just an empty "", we still need that in order to deterimine which value was in which index.
                            field = "Empty Citation"
                        if field == '' and "#VER" in line:
                            # just an empty "", we still need that in order to deterimine which value was in which index.
                            field = " "
                    else:
                        field += line[i]
                elif line[i] == '{':
                    l, i = self.read_line(line, i + 1)
                    res.append(l)
                elif line[i] == '}':
                    if field:
                        res.append(field)
                    return res, i
                elif (line[i] in (' ', '\t')):
                    if field:
                        res.append(field)
                        field = ''
                elif line[i] == '"':
                    citation = True
                else:
                    field += line[i]
            i += 1
        if field:
            res.append(field)
        return res

    @api.model
    def read_file(self, text_list, i=0):
        # ~ _logger.warning(f"{text_list}")
        res = []
        last_line = None
        while i < len(text_list):
            _logger.debug(i)
            if text_list[i] == '{':
                _logger.debug('down')
                l, i = self.read_file(text_list, i + 1)
                last_line['lines'] = l
            elif text_list[i] == '}':
                _logger.debug('up')
                return res, i
            else:
                l = self.read_line(text_list[i])
                last_line = {}
                for x in range(len(l)):
                    if x == 0:
                        last_line['label'] = l[x]
                    else:
                        last_line[x] = l[x]
                res.append(last_line)
            i += 1
        return res

    def get_missing_accounts_series(self):
        if self.data:
            data = self.cleanse_with_fire(self.data)
            _logger.warning("missing accounts")
            missing_accounts = self.env['account.account'].check_missing_accounts(self._import_accounts_series(data)[0])
            for account in missing_accounts:
                sie_account_id = self.env['account.sie.account'].search([
                    ('code', '=', account[0]), ('wizard_id', '=', self.id)
                ], limit=1)
                if not sie_account_id:
                    self.write({
                        'account_line_ids': [
                            (0, 0, {
                                'code': account[0], 'name': account[1],
                                # 'user_type': account_type[0].id,
                                # "reconcile": be_reconcilable
                            })
                        ]
                    })
                else:
                    self.write({
                        'account_line_ids': [
                            (1, sie_account_id.id, {
                                'code': account[0], 'name': account[1],
                                # "reconcile": be_reconcilable
                            })
                        ]
                        })


    def send_form(self):
        self.ensure_one()

        if self.data:  # IMPORT TRIGGERED
            data = self.cleanse_with_fire(self.data)
            if self.create_balance_posts and not self.balance_journal_id:
                raise UserError("Please Select a journal for balance posts")
                
            for serie_line in self.serie_to_journal_ids:
                if serie_line.name == False or serie_line.journal_id == False:
                    raise UserError("Please set Serie and Journal on the Serie To Journal table")
            checked, missing_accounts, missing_series, missing_periods = self.check_import_file(data)
            _logger.warning(f"{checked=}, {missing_accounts=}, {missing_series=}")
            if not checked:
                formatstring = ""
                if missing_accounts:
                    formatstring += "Missing Accounts \n"
                    for account in missing_accounts:
                        formatstring += account[0] + ": " + account[1] + "\n"
                if missing_series:
                    formatstring += "Missing Series \n"
                    for missing_serie in missing_series:
                        formatstring += missing_serie + "\n"
                raise UserError(formatstring)
            ver_ids = self._import_ver(data)
            action = self.env['ir.actions.act_window']._for_xml_id('account.action_move_journal_line')
            action['res_ids'] = ver_ids
            return action
        else:
            move_ids = []
            ib_dict = {}
            ub_dict = {}
            res_dict = {}

            
            if self.sie_type == "4i" or self.sie_type == "4e":
                search = []
                search.append(('state', '=', 'posted'))
                search.append(('company_id.id', '=', self.env.company.id))
                # Two ways to narrow the export, and the view shows one at a
                # time: a date interval, or a fiscal year with its periods.
                if self.use_date_interval:
                    if self.date_start:
                        search.append(('date', '>=', self.date_start))
                    if self.date_stop:
                        search.append(('date', '<=', self.date_stop))
                else:
                    # Ported 2026-10-30: account.move has no period_id. Filter
                    # on the date window of the fiscal year / its periods.
                    if self.fiscalyear_ids:
                        search.append(('date', '>=', self.fiscalyear_ids.date_from))
                        search.append(('date', '<=', self.fiscalyear_ids.date_to))
                    if self.period_ids:
                        search.append(('date', '>=', min(self.period_ids.mapped('date_start'))))
                        search.append(('date', '<=', max(self.period_ids.mapped('date_stop'))))
                if self.journal_ids:
                    search.append(('journal_id', 'in', [j.id for j in self.journal_ids]))
                if self.partner_ids:
                    search.append(('partner_id', 'in', [p.id for p in self.partner_ids]))
                move_ids = self.env['account.move'].search(search)
                if self.account_ids:
                    accounts = [l.move_id.id for l in self.env['account.move.line'].search(
                        [('account_id', 'in', [a.id for a in self.account_ids])])]
                    move_ids = move_ids.filtered(lambda r: r.id in accounts)
                    
            if self.sie_type == "4e":
                balance_accounts = self.env['account.account'].search([
                  ('company_ids', 'in', self.env.company.id),
                  ('code', '!=', False),
                  ('code', '>=', '1000'),
                  ('code', '<=', '2999')
                ])

                result_accounts = self.env['account.account'].search([
                 ('company_ids', 'in', self.env.company.id),
                 ('code', '!=', False),
                 ('code', '>=', '3000'),
                 ('code', '<=', '8999')
                ])
                ib_dict = self.get_sie_value_dict(balance_accounts, include_current_year = False)
                ub_dict = self.get_sie_value_dict(balance_accounts, include_current_year = True)
                res_dict = self.get_sie_value_dict(result_accounts, just_current_year = True)
            self.write(
                {'state': 'get', 'data': base64.encodebytes(self.make_sie(move_ids, ib_dict, ub_dict, res_dict)),
                 'filename': self._sie_export_filename()})

        return {
            'type': 'ir.actions.act_window',
            'res_model': 'account.sie',
            'view_mode': 'form',
            'view_type': 'form',
            'res_id': self.id,
            'views': [(False, 'form')],
            'target': 'new',
        }
    
    @api.model
    def _get_fiscalyear_index(self, fiscalyear, all_fiscal_years):
        fiscalyear_index = next(
            (index for index, fy in enumerate(all_fiscal_years) if fy.id == fiscalyear.id), 0)
        return fiscalyear_index


    def get_sie_value_dict(self, accounts, include_current_year=False, just_current_year=False):#Not done yet
        self.ensure_one()
        all_fiscal_years = self.env['account.fiscal.year'].search(
            [('company_id', '=', self.env.company.id)], order='date_from ASC')
        current_fiscalyear_index = self._get_fiscalyear_index(self.current_transaction_year, all_fiscal_years)
        formated_result = []
        for fiscalyear in self.fiscalyear_4e_ids:
            fiscalyear_index = self._get_fiscalyear_index(fiscalyear, all_fiscal_years)
            year_nr = fiscalyear_index - current_fiscalyear_index
            if include_current_year:
               years = all_fiscal_years[0:fiscalyear_index + 1]
            else:
                years = all_fiscal_years[0:fiscalyear_index]
                if not years: #We're at the first fiscalyear configured so there is no fiscalyear set up to get IB from. We skip.
                    continue
            if just_current_year:
                years = fiscalyear
            _logger.warning(f"{years=}")
            search = []
            search.append(('move_id.state', '=', 'posted'))
            search.append(('move_id.company_id', '=', self.env.company.id))
            # Ported 2026-10-30: account.move has no period_id. Both branches
            # now filter on the date window — "go_by_period" was only a way of
            # expressing the same span through periods.
            search.append(('move_id.date', '>=', years[0].date_from))
            search.append(('move_id.date', '<=', years[-1].date_to))
            search.append(('account_id.id', 'in', accounts.ids))
            result = self.env['account.move.line'].read_group(
                search,
                ['account_id', 'debit', 'credit'],
                ['account_id']
            )
            for res in result:
                better_dict = {}
                better_dict['yearnr'] = year_nr
                better_dict['account_code'] = self.env['account.account'].browse(res['account_id'][0]).code
                better_dict['balance'] = res['debit'] - res['credit']
                formated_result.append(better_dict)
        return formated_result
        
    def _sie_export_filename(self):
        """Build a readable SIE file name instead of the hardcoded 'filename.se'.

        The SIE4 convention is <company>-<from>-<to>.se, e.g.
        aronssons-montage-ab-2026-01-01-2026-12-31.se. The company part is
        slugified (lowercase, ASCII, dashes) because the file ends up in
        browsers and mail clients where a name with spaces and a-ring is
        mangled. The period falls back to the fiscal year, then to today.
        """
        self.ensure_one()
        company = self.company_id or self.env.company
        name = company.name or "company"
        slug = unicodedata.normalize("NFKD", name)
        slug = slug.encode("ascii", "ignore").decode("ascii")
        slug = re.sub(r"[^a-zA-Z0-9]+", "-", slug).strip("-").lower() or "company"

        date_from = self.date_start
        date_to = self.date_stop
        if not (date_from and date_to) and self.fiscalyear_ids:
            date_from = date_from or self.fiscalyear_ids.date_from
            date_to = date_to or self.fiscalyear_ids.date_to
        if not (date_from and date_to):
            today = fields.Date.context_today(self)
            date_from = date_to = today

        return "%s-%s-%s.se" % (slug, date_from, date_to)

    def make_sie(self, ver_ids, ib_dict, ub_dict, res_dict):
        def get_fiscalyears(ver_ids):
            # Ported 2026-10-30: account.move has no period_id. Derive the
            # fiscal year from the move date.
            FiscalYear = self.env['account.fiscal.year']
            year_list = set()
            for ver in ver_ids:
                fy = FiscalYear.search([
                    ('company_id', '=', ver.company_id.id),
                    ('date_from', '<=', ver.date),
                    ('date_to', '>=', ver.date),
                ], limit=1)
                if fy:
                    year_list.add(fy)
            return year_list

        def get_accounts_ver(ver_ids):
            return ver_ids.mapped('line_ids.account_id')

        def get_accounts_sie_dict(sie_dict):
            dict_accounts = []
            if sie_dict:
                for line in sie_dict:
                    dict_accounts.append(line['account_code'])
                dict_accounts = set(dict_accounts)
                dict_accounts_records = self.env['account.account']
                for line in dict_accounts:
                    dict_accounts_records += self.env['account.account'].search([('code', '=', line)])
                return dict_accounts_records

        def get_accounts(ver_ids, ib_dict, ub_dict, res_dict):
            accounts = self.env['account.account']
            if ver_ids:
                accounts = accounts | get_accounts_ver(ver_ids)
            if ib_dict:
                accounts = accounts | get_accounts_sie_dict(ib_dict)
            if ub_dict:
                accounts = accounts | get_accounts_sie_dict(ub_dict)
            if res_dict:
                accounts = accounts | get_accounts_sie_dict(res_dict)
                
            accounts = sorted(accounts, key=lambda r: r.code, reverse=True)
            return accounts

        if len(self) > 0:
            sie_form = self[0]
        company = self.env.company
        if ver_ids:
            fiscalyear = self.env['account.fiscal.year'].search([
                ('company_id', '=', ver_ids[0].company_id.id),
                ('date_from', '<=', ver_ids[0].date),
                ('date_to', '>=', ver_ids[0].date),
            ], limit=1)
        else:
            fiscalyear = self.current_transaction_year
        user = self.env['res.users'].browse(self._context['uid'])

        str = ''
        str += '#FLAGGA 0\n'
        str += '#PROGRAM "Odoo" %s\n' % odoo.service.common.exp_version()['server_serie']
        str += '#FORMAT PC8\n'  # ,Anger vilken teckenuppsattning som anvants
        str += '#GEN %s\n' % fields.Date.today().strftime("%Y%m%d")
        str += '#SIETYP 4\n'
        
        #RAR can be come from #TRAN, #UB, #RES and #IB atm so need to go trough them
        fiscalyears = get_fiscalyears(ver_ids)
        if ib_dict:
           for fiscalyear_ib in set([d['yearnr'] for d in ib_dict if 'yearnr' in d]):
               fiscalyears = fiscalyears | self._get_accountfiscalyear_from_index(fiscalyear_ib)
        if ub_dict:
           for fiscalyear_ub in set([d['yearnr'] for d in ub_dict if 'yearnr' in d]):
               fiscalyears = fiscalyears | self._get_accountfiscalyear_from_index(fiscalyear_ub)
        if res_dict:
           for fiscalyear_res in set([d['yearnr'] for d in res_dict if 'yearnr' in d]):
               fiscalyears = fiscalyears | self._get_accountfiscalyear_from_index(fiscalyear_res)
        fiscalyears = sorted(fiscalyears, key=lambda r: r.date_from, reverse=True)
        for fiscalyear in fiscalyears:
            str += '#RAR %s %s %s\n' % (self._get_rar_code(fiscalyear), fiscalyear.date_from.strftime("%Y%m%d"),
                                        fiscalyear.date_to.strftime("%Y%m%d"))
            
        #for fiscalyear in get_fiscalyears(ver_ids):
        #   str += '#RAR %s %s %s\n' % (self._get_rar_code(fiscalyear), fiscalyear.date_start.strftime("%Y%m%d"),
        #                                fiscalyear.date_stop.strftime("%Y%m%d"))
        #if ib_dict:
        #   for fiscalyear_ib in set([d['yearnr'] for d in ib_dict if 'yearnr' in d]):
        #       fiscalyear = self._get_accountfiscalyear_from_index(fiscalyear_ib)
        #       str += '#RAR %s %s %s\n' % (self._get_rar_code(fiscalyear), fiscalyear.date_start.strftime("%Y%m%d"),
        #                                fiscalyear.date_stop.strftime("%Y%m%d"))
               
        
        str += '#FNAMN "%s"\n' % company.name
        str += '#ORGNR %s\n' % company.company_registry
        str += '#ADRESS "%s" "%s" "%s %s" "%s"\n' % (
            user.display_name, company.street, company.zip, company.city, company.phone)
        str += '#KPTYP %s\n' % (company.kptyp if company.kptyp else 'BAS2015')

        for account in get_accounts(ver_ids, ib_dict, ub_dict, res_dict):
            str += '#KONTO %s "%s"\n' % (account.code, account.name)
        ub = {}
        ub_accounts = []
        for ver in ver_ids:
            # ~ _logger.warning(f"{ver=}")
            # Ported 2026-10-30: account.move has no period_id and
            # account.period has no 'special' flag (no opening-balance period
            # in the new model) — every move is a normal verification.
            if True:
                str += '#VER %s "%s" %s "%s" %s %s\n{\n' % (self.escape_sie_string(ver.journal_id.type), ver.id,
                                                            self.escape_sie_string(ver.date.strftime("%Y%m%d")),
                                                            self.escape_sie_string(self.fix_empty(ver.narration))[:20],
                                                            self.escape_sie_string(ver.create_date.strftime("%Y%m%d")),
                                                            self.escape_sie_string(ver.create_uid.login))
                for trans in ver.line_ids:
                    if trans.display_type == "line_note" or trans.display_type == 'line_section':
                        continue
                    str += '#TRANS %s {} %s %s "%s" %s %s\n' % (
                        self.escape_sie_string(trans.account_id.code), trans.debit - trans.credit,
                        self.escape_sie_string(trans.date.strftime("%Y%m%d")),
                        self.escape_sie_string(self.fix_empty(trans.name)), trans.quantity,
                        self.escape_sie_string(trans.create_uid.login))
                    if trans.account_id.code not in ub:
                        ub[trans.account_id.code] = 0.0
                    ub[trans.account_id.code] += trans.debit - trans.credit
                str += '}\n'

        for ib_val in ib_dict:  # {'yearnr': -1, 'account_code': '1079', 'balance': 5000.0}, # IB
            str += '#IB %s %s %s\n' % (
                ib_val['yearnr'], ib_val['account_code'],
                ib_val['balance'])
            _logger.warning('#IB %s %s %s\n' % (
                ib_val['yearnr'], ib_val['account_code'],
                ib_val['balance']))
                
                
        for ub_val in ub_dict:  # {'yearnr': -1, 'account_code': '1079', 'balance': 5000.0}, # IB
            str += '#UB %s %s %s\n' % (
                ub_val['yearnr'], ub_val['account_code'],
                ub_val['balance'])
            _logger.warning('#UB %s %s %s\n' % (
                ub_val['yearnr'], ub_val['account_code'],
                ub_val['balance']))
                
        for res_val in res_dict:  # {'yearnr': -1, 'account_code': '1079', 'balance': 5000.0}, # IB
            str += '#RES %s %s %s\n' % (
                res_val['yearnr'], res_val['account_code'],
                res_val['balance'])
            _logger.warning('#RES %s %s %s\n' % (
                res_val['yearnr'], res_val['account_code'],
                res_val['balance']))
        # TODO #RES OCH #UB Borde vara för nyvarande

        return str.encode('cp437', 'xmlcharrefreplace')  # ignore

    @api.model
    def escape_sie_string(self, s):
        return s.replace('\n', ' ').replace('\\', '\\\\').replace('"', '\\"')
        
    def _get_accountfiscalyear_from_index(self, index):
        # When given an index it will use the Current Fiscal Year set and the index to figure out an account.fiscalyear to return.
        all_fiscal_years = self.env['account.fiscal.year'].search(
            [('company_id', '=', self.env.company.id)], order='date_from ASC')
        current_fiscalyear_index = next(
            (index for index, fy in enumerate(all_fiscal_years) if fy.id == self.current_transaction_year.id), 0)
        
        fiscalyear = all_fiscal_years[current_fiscalyear_index + index]
        return set(fiscalyear)
        
        

    @api.model
    def export_sie(self, ver_ids):
        if len(self) < 1:
            sie_form = self.create({})
        else:
            sie_form = self[0]
        _logger.info('export: %s' % ver_ids)
        result = sie_form.make_sie(ver_ids)
        filetest = base64.b64encode(result)
        sie_form.write(
            {'state': 'get', 'data': base64.b64encode(sie_form.make_sie(ver_ids)), 'filename': self._sie_export_filename()})
        view = self.env.ref('l10n_se_sie.wizard_account_sie', False)
        _logger.info('view %s sie_form %s %s %s' % (
            view, sie_form, sie_form.sie_file, base64.b64encode(sie_form.make_sie(ver_ids))))
        # ~ sie_form.write({'state': 'get', 'data': base64.b64encode(self.make_sie()) })
        return {
            'name': _('SIE-export'),
            'type': 'ir.actions.act_window',
            'res_model': 'account.sie',
            'view_mode': 'form',
            'view_type': 'form',
            'res_id': sie_form.id,
            'views': [(view.id, 'form')],
            'view_id': view.id,
            'target': 'new',
        }

    # if narration is null, return empty string instead of parsing to False
    def fix_empty(self, narration):
        if (narration):
            return narration
        else:
            return ''

        '''
    def sietyp(self):
        return correct type. some if cases.
        Typ 1 Årssaldon. Innehåller årets ingående och utgående saldon för samtliga konton i kontoplanen
        Typ 2 Periodsaldon. Innehåller all information från typ 1 samt månadsvisa saldoförändringar för samtliga konton.
        Typ 3 Objektsaldon. Identisk med typ 2, men saldon finns även på objektnivå, t ex kostnadsställen och projekt.
        Typ 4 Transaktioner. Identisk med typ 3, men innehåller även samtliga verifikationer för räkenskapsåret. Detta filformat kan användas för export av årets grundboksnoteringar till ett program för transaktionsanalys
        Typ 4i Transaktioner. Innehåller endast verifikationer. Filformatet används när ett försystem, t ex ett löneprogram eller ett faktureringsprogram ska generera bokföringsorder för inläsning i bokföringssystemet.
        '''

    def import_sie(self):
        sie_form = self[0]
        raise UserError(sie_form.data)
        # ~ result = {}
        # ~ for product_data in self.browse(cr, uid, ids, context=context):
        # ~ result[product_data.id] = product_data['file_path']
        # ~ return result
        # ~ return result

        # _logger.warning('\n%s' % base64.encodestring(args.get('data').read()))

    def _stringSplit(self, string):
        tempString = ""
        splitList = []
        quote = False
        for s in range(0, len(string)):
            if (not quote and string[s] == '"'):
                quote = True
                tempString += string[s]
            elif (quote and string[s] == '"'):
                quote = False
                tempString += string[s]
                if (len(tempString) > 0):
                    splitList.append(tempString)
                tempString = ""
            elif (quote and string[s] == ' '):
                tempString += string[s]
            elif (not quote and string[s] == ' '):
                if (len(tempString) > 0):
                    splitList.append(tempString)
                tempString = ""
            elif (not quote and s == len(string) - 1 and not string[s] == ' '):
                tempString += string[s]
                splitList.append(tempString)
            else:
                tempString += string[s]
        return splitList
        

    def _import_accounts_series(self, data):
        #Just returns accounts used in file
        #Just returns series in file
        accounts = []
        series = []
        for line in data:
            if line['label'] == '#KONTO':
                _logger.debug(line)
                # During the process of reading the example file we sometimes don't have a value in index 2. This happens when a line in the example file looks like this ' #KONTO 3019 "" '
                if len(line) < 3:
                    accounts.append((line[1], ""))
                else:
                    accounts.append((line[1], line[2]))
            if line['label'] == '#VER':
                series.append(line[1])
        return accounts,series

    def _check_periods(self, data):
        missing_period = []
        for line in data:
            if line['label'] == '#VER':
                dt = line.get(3)
                try:
                    #self.env['account.period'].find(dt=line[3]) #Expected singleton
                    self.env['account.period'].search([], limit=1).find(
                        dt=dt,
                        company_id=self.company_id.id)  # The find method has self.ensure_one, which is why i find one record.
                except UserError:
                    _logger.warning(f"{line[3]=}")
                    if not missing_period:
                        missing_period = [dt, dt]
                    elif line[3] < missing_period[0]:
                        missing_period[0] = dt
                    elif line[3] > missing_period[1]:
                        missing_period[1] = dt
        _logger.warning(f"{missing_period=}")
        return missing_period
        
    def postfix_line_vals(self, line_vals):
        #Purpose is to inherit and if changes are need they can be made here.
        return line_vals

    def _import_ver(self, data):
        self.ensure_one()
        journal_types = []
        ver_ids = self.env['account.move']

        tag_table = {}
        ib_line_vals = []
        ib_move_id = False
        for line in data:
            if line['label'] == '#VER':

                list_date = line.get(3)  # date
                list_ref = line.get(1, " ") + ' ' + line.get(2, " ") + ' ' + line.get(4, " ")  # reference
                list_sign = line.get(5)  # sign
                list_regdatum = line.get(5)  # created_date

                move_journal_id = False
                if self.move_journal_id:
                   move_journal_id = self.move_journal_id.id
                else:
                    serie_to_journal_lines = self.serie_to_journal_ids.filtered(lambda x: x.name == line.get(1))
                    if len(serie_to_journal_lines) > 1:
                        serie_to_journal_lines_warning = "There are two lines the same series.\n"
                        for serie_to_journal_line in serie_to_journal_lines:
                            serie_to_journal_lines_warning += f"{serie_to_journal_line.name} = {serie_to_journal_line.journal_id.name} \n"
                        serie_to_journal_lines_warning += "Please remove one of the lines."
                        raise UserError(serie_to_journal_lines_warning)

                    elif len(serie_to_journal_lines) == 1:
                        move_journal_id = serie_to_journal_lines.journal_id.id
                    
                ver_id = self.env['account.move'].with_context({'check_move_period_validity': False}).create({
                    'journal_id': move_journal_id,
                    'date': list_date[0:4] + '-' + list_date[4:6] + '-' + list_date[6:],
                    'ref': list_ref,
                })
                ver_ids += ver_id

                for l in line.get('lines', []):

                    if l['label'] == '#TRANS':
                        # https://sie.se/wp-content/uploads/2020/05/SIE_filformat_ver_4B_080930.pdf
                        # Documentation om hur en ver post ska se ut, den har ett antal frivilliga poster så det är jätte strörrande
                        # Format:#TRANS kontonr {objektlista} belopp transdat(Frivilig) transtext(Frivilig) kvantitet(Frivilig) sign(Frivilig)

                        trans_code = l[1]
                        trans_object = [(l[2][i * 2], l[2][i * 2 + 1]) for i in range(int(len(l[2]) / 2))]
                        trans_balance = l[3]
                        trans_name = '#'
                        trans_date = l.get(4)
                        trans_name = l.get(5)
                        trans_quantity = l.get(6)
                        trans_sign = l.get(7)
                        code = self.env['account.account'].search(
                            [('code', '=', trans_code), ("company_ids", 'in', [self.company_id.id])],
                            limit=1)

                        # period_id = self.env['account.period'].search(
                        #     [], limit=1
                        # ).find(dt=list_date, company_id=self.company_id.id).id
                        # _logger.debug(
                        #     '\n account_id :%s\n balance: %s\n period_id: %s' % (code, trans_balance, period_id)
                        # )

                        if trans_date and trans_date != "Empty Citation":
                            formated_date = trans_date[0:4] + '-' + trans_date[4:6] + '-' + trans_date[6:]
                        else:
                            formated_date = ver_id.date

                        if trans_name and trans_name == "Empty Citation":
                            trans_name = ""

                        #tags = []
                        #tag_model = self.env['account.analytic.tag']
                        #for tag_type, tag_val in trans_object:
                        #    tag_name_prefix = f"{tag_val} %"  # Equivalent to 'regex': "^{tag_val} .*$"
                        #    if tag_name_prefix not in tag_table:
                        #        matching_tag = tag_model.search([('name', '=like', tag_name_prefix)])
                        #        if len(matching_tag) == 0:
                        #            raise UserError(
                        #                f"Missing tag for {'project' if tag_type == '6' else 'cost center'} {tag_val}")
                        #        if len(matching_tag) > 1:
                        #            raise UserError(
                        #                f"Too many tags matching {'project' if tag_type == '6' else 'cost center'} {tag_val}")
                        #        tag_table[tag_name_prefix] = matching_tag.id

                        #    tags.append((4, tag_table[tag_name_prefix], 0))

                        line_vals = {
                                'account_id': code.id,
                                'credit': float(trans_balance) < 0 and float(trans_balance) * -1 or 0.0,
                                'debit': float(trans_balance) > 0 and float(trans_balance) or 0.0,
                                #'analytic_tag_ids': tags,
                                'date': formated_date,
                                'name': trans_name,
                                'move_id': ver_id.id,
                                'currency_id': code.currency_id.id if code.currency_id else self.company_id.currency_id.id
                        }

                        line_vals = self.postfix_line_vals(line_vals)
                        
                        context_copy = self.env.context.copy()
                        context_copy.update({'check_move_validity': False, 'check_move_period_validity': False})
                        trans_id = self.with_context(context_copy).env['account.move.line'].create(line_vals)
                        #self.with_context(context_copy).env['account.move.line'].browse(
                        #    trans_id.id)._compute_analytic_account_id()
                        tax_line_id = self.env['account.tax'].search([('name', '=ilike', trans_name)]).id
                        if tax_line_id:
                            trans_id.tax_line_id = tax_line_id

            elif line['label'] == '#IB' and self.create_balance_posts and self.balance_journal_id:#TODO
                year_num = int(line.get(1))  # Opening period for current fiscal year
                first_date_of_year = '%s-01-01' % (datetime.today().year + year_num)
                # Ported 2026-10-30: account.move has no period_id and the new
                # model has no 'special' opening period — the opening balance
                # is simply a move dated on the first day of the year.
                ib_account = self.env['account.account'].search(
                    [('code', '=', line.get(2)), ("company_ids", 'in', [self.company_id.id])])
                ib_amount = line.get(3)
                ib_qnt = line.get(4)  # We already have a amount, what is the purpose of having a quantity as well

                ib_move_journal_id = self.balance_journal_id.id
                if not ib_move_id:
                    ib_move_id = self.env['account.move'].with_context({'check_move_period_validity': False}).create({
                        'journal_id': ib_move_journal_id,
                        'date': first_date_of_year,
                        'ref': "IB",
                        'is_incoming_balance_move': True,
                    })

                line_vals = {
                    'account_id': ib_account.id,
                    'credit': float(ib_amount) < 0 and float(ib_amount) * -1 or 0.0,
                    # If ib_amount is negativ then we create a credit line in the account move otherwise a debit line
                    'debit': float(ib_amount) > 0 and float(ib_amount) or 0.0,
                    'date': first_date_of_year,
                    'name': "#IB",
                    'move_id': ib_move_id.id,
                    'currency_id': ib_account.currency_id.id if ib_account.currency_id else self.company_id.currency_id.id
                }
                # ~ _logger.warning(f"{line_vals=}")
                context_copy = self.env.context.copy()
                context_copy.update({'check_move_validity': False, 'check_move_period_validity': False})
                trans_id = self.with_context(context_copy).env['account.move.line'].create(line_vals)

        # Depending on the accounts used odoo will self balance the account moves by adding an opposite account,
        # problem is that we don't know if that has happened or not.
        # Checking if account move is balanced.
        opposite_account = self.env['account.account'].search(
            [("company_ids", 'in', [self.company_id.id]), ('code', '=', '1930')])
        move_balance = 0
        if ib_move_id:
            for line in ib_move_id.line_ids:
                move_balance += line.balance
            if move_balance != 0:
                line_vals = {
                    'account_id': opposite_account.id,
                    'credit': float(move_balance) > 0 and float(move_balance) or 0.0,
                    # If ib_amount is negativ then we create a credit line in the account move otherwise a debit line
                    'debit': float(move_balance) < 0 and float(move_balance) * -1 or 0.0 or 0.0,
                    'date': first_date_of_year,
                    'name': "#IB",
                    'move_id': ib_move_id.id,
                }
                self.with_context(context_copy).env['account.move.line'].create(line_vals)

        return ver_ids
