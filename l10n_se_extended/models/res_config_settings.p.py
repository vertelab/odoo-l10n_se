# -*- coding: utf-8 -*-

from odoo import api, fields, models, _


class ResConfigSettings(models.TransientModel):
    _inherit = 'res.config.settings'

    # ==================================================================
    # 1. Standardrapporter
    # ==================================================================
    module_account_financial_report = fields.Boolean(
        string=_('Financial Reports'),
        help=_('General Ledger, Trial Balance, Aged Partner Balance, Journal Ledger, Open Items. '
             'Installs OCA account_financial_report.'),
    )
    module_l10n_se_account_financial_report = fields.Boolean(
        string=_('Swedish Report Templates'),
        help=_('Swedish-styled Balance Sheet and Income Statement. Installs l10n_se_account_financial_report.'),
    )
    module_l10n_se_mis = fields.Boolean(
        string=_('MIS Builder'),
        default=True,
        help=_('Pre-built MIS report templates for Swedish accounting. Installs l10n_se_mis.'),
    )
    # MIS report package selector (dropdown)
    mis_report_package = fields.Selection([
        ('none', 'None'),
        ('k2', 'K2 (Aktiebolag)'),
        ('k3', 'K3 (Aktiebolag)'),
        ('k2_filial', 'K2 (Filial)'),
        ('k2_forening', 'K2 (Ekonomisk förening)'),
        ('k2_handelsbolag', 'K2 (Handelsbolag)'),
        ('k3_koncern', 'K3 (Koncern)'),
        ('kommun', 'Kommun'),
    ], string=_('Report Package'),
        help=_('Select which MIS report package to install — balansräkning, '
             'resultaträkning, kassaflödesanalys. Requires MIS Builder.'))
    # Hidden module fields — set by onchange
    module_l10n_se_mis_k2 = fields.Boolean()
    module_l10n_se_mis_k3 = fields.Boolean()
    module_l10n_se_mis_k2_filial = fields.Boolean()
    module_l10n_se_mis_k2_forening = fields.Boolean()
    module_l10n_se_mis_k2_handelsbolag = fields.Boolean()
    module_l10n_se_mis_k3_koncern = fields.Boolean()
    module_l10n_se_mis_kommun = fields.Boolean()
    module_mis_builder_cash_flow = fields.Boolean(
        string=_('Cash Flow Statement'),
        help=_('Cash flow statement for MIS Builder. Installs OCA mis_builder_cash_flow.'),
    )

    # ==================================================================
    # 2. Bank & Payments (inkl. bankimport och avstämning)
    # ==================================================================
    module_account_payment_order = fields.Boolean(
        string=_('Payment Orders (Bankgiro/Plusgiro/SEPA)'),
        help=_('Create payment orders for SEPA, Bankgiro and Plusgiro. '
             'Installs OCA account_payment_order + l10n_se_account_payment_order + l10n_se_credit_transfer.'),
    )
    module_account_payment_order_sepa_seb = fields.Boolean(
        string=_('SEB SEPA Fix'),
        help=_('SEB-specific SEPA payment format. Installs account_payment_order_sepa_seb.'),
    )
    module_account_payment_order_autogiro = fields.Boolean(
        string=_('Autogiro (Direct Debit)'),
        help=_('Swedish Autogiro direct debit. Installs account_payment_order_autogiro.'),
    )
    module_account_enablebanking = fields.Boolean(
        string=_('Auto Bank Sync (PSD2)'),
        help=_('Automatic bank sync via Enable Banking API. Installs account_enablebanking.'),
    )
    module_l10n_se_mynt = fields.Boolean(
        string=_('Mynt Corporate Cards'),
        help=_('Integration with Mynt corporate cards. Installs l10n_se_mynt.'),
    )
    module_account_fortnox = fields.Boolean(
        string=_('Fortnox Integration'),
        help=_('Data migration and sync with Fortnox. Installs account_fortnox.'),
    )
    module_l10n_se_account_bank_statement_import = fields.Boolean(
        string=_('Swedish Bank Statement Import'),
        help=_('Import bank statements in Swedish formats (Bankgiro, BGMax). '
             'Installs l10n_se_account_bank_statement_import.'),
    )
    module_l10n_se_ocr_reconcile = fields.Boolean(
        string=_('OCR Reconciliation'),
        help=_('Automatic OCR-based reconciliation for Swedish payment references. '
             'Installs l10n_se_ocr_reconcile.'),
    )

    # ==================================================================
    # 3. Supplier Invoices
    # ==================================================================
    module_account_invoice_ai = fields.Boolean(
        string=_('AI Invoice Processing'),
        help=_('Digitize your PDF or scanned documents using AI. '
             'Installs the account_invoice_ai module.'),
    )
    module_account_invoice_ai_3way_match = fields.Boolean(
        string=_('AI 3-Way Match'),
        help=_('AI-powered PO/receipt/invoice matching. Requires AI Invoice Processing. '
             'Installs account_invoice_ai_3way_match.'),
    )
    module_account_3way_match_ce = fields.Boolean(
        string=_('Manual 3-Way Match'),
        help=_('Manual purchase order / receipt / invoice matching. Installs account_3way_match_ce.'),
    )
    module_account_import_excel = fields.Boolean(
        string=_('Excel Invoice Import'),
        help=_('Mass import invoices from Excel. Installs account_import_excel.'),
    )

    # ==================================================================
    # 4. Customer Invoices
    # ==================================================================
    module_account_due_reminder = fields.Boolean(
        string=_('Payment Reminders'),
        help=_('Automated payment reminders for overdue invoices. Installs account_due_reminder.'),
    )
    module_account_mass_invoice_generation = fields.Boolean(
        string=_('Mass Invoice Generation'),
        help=_('Generate invoices in bulk. Installs account_mass_invoice_generation.'),
    )
    module_account_bulk_invoices = fields.Boolean(
        string=_('Bulk Invoice Operations'),
        help=_('Bulk operations (print, send, validate). Installs account_bulk_invoices.'),
    )

    # ==================================================================
    # 5. Tax & Authorities
    # ==================================================================
    module_l10n_se_tax_report = fields.Boolean(
        string=_('Tax Reports & SKV API'),
        help=_('VAT, AGD, periodic summary via Skatteverket API. Installs l10n_se_tax_report.'),
    )
    module_l10n_se_tax_account = fields.Boolean(
        string=_('Tax Account Reconciliation'),
        help=_('Two-column tax account reconciliation vs Skatteverket API. Installs l10n_se_tax_account.'),
    )
    module_l10n_se_agi = fields.Boolean(
        string=_('AGI (Individual Reporting)'),
        help=_('Monthly AGI to Skatteverket via API. Installs l10n_se_agi.'),
    )
    module_l10n_se_intrastat_product = fields.Boolean(
        string=_('Intrastat (SCB)'),
        help=_('Intrastat reporting to SCB. Installs l10n_se_intrastat_product.'),
    )
    module_l10n_se_tax_report_payment_order = fields.Boolean(
        string=_('Tax Payment Orders'),
        help=_('Payment orders for tax payments. Installs l10n_se_tax_report_payment_order.'),
    )

    # ==================================================================
    # 6. Period & Closing
    # ==================================================================
    module_account_fiscal_year_vrtl = fields.Boolean(
        string=_('Swedish Periods'),
        help=_('Swedish fiscal periods with closing controls. '
             'Installs account_fiscal_year_vrtl.'),
    )
    module_account_closed = fields.Boolean(
        string=_('Period Lock'),
        help=_('Lock periods to prevent changes after closing. Installs account_closed.'),
    )
    module_account_auto_reverse_vrtl = fields.Boolean(
        string=_('Auto-Reverse Entries'),
        help=_('Automatically reverse journal entries next period. Installs account_auto_reverse_vrtl.'),
    )
    module_account_deferred_revenue_expenses = fields.Boolean(
        string=_('Deferred Revenue & Expenses'),
        help=_('Automatic revenue/expense accruals. Installs account_deferred_revenue_expenses.'),
    )
    module_account_inter_company_rules_ce = fields.Boolean(
        string=_('Inter-Company Rules'),
        help=_('Automatic inter-company transactions. Installs account_inter_company_rules_ce.'),
    )

    # ==================================================================
    # 7. Year-End Closing
    # ==================================================================
    module_l10n_se_bokslut = fields.Boolean(
        string=_('Year-End Closing'),
        help=_('Closing checklist, tax calculation, adjustments, annual report. Installs l10n_se_bokslut.'),
    )

    # ==================================================================
    # 8. Budget & Forecast
    # ==================================================================
    module_account_mis_budget = fields.Boolean(
        string=_('MIS Budget Management'),
        help=_('MIS-based budgets with budget vs actual. Installs account_mis_budget.'),
    )
    module_account_mis_budget_forecast = fields.Boolean(
        string=_('Dynamic Forecast'),
        help=_('Dynamic forecast replacing budget with actuals. Installs account_mis_budget_forecast.'),
    )
    module_account_budget_analytic_account = fields.Boolean(
        string=_('Budget per Analytic Account'),
        help=_('Budgets per project/department. Installs account_budget_analytic_account.'),
    )

    # ==================================================================
    # 9. Assets
    # ==================================================================
    module_account_asset_change = fields.Boolean(
        string=_('Asset Management'),
        help=_('Extended asset management with change tracking. Installs account_asset_change.'),
    )
    module_account_asset_lot_stock = fields.Boolean(
        string=_('Asset Lot/Serial Tracking'),
        help=_('Track assets by lot/serial number. Installs account_asset_lot_stock.'),
    )
    module_account_asset_management_grant = fields.Boolean(
        string=_('Asset Grants'),
        help=_('Grants and subsidies for assets. Installs account_asset_management_grant.'),
    )
    module_account_loan_template = fields.Boolean(
        string=_('Loan Management'),
        help=_('Loan templates and accounting. Installs account_loan_template.'),
    )

    # ==================================================================
    # 10. SIE & Migration
    # ==================================================================
    module_l10n_se_sie = fields.Boolean(
        string=_('SIE Import/Export (Full)'),
        help=_('Full SIE4 import/export with dimensions. Installs l10n_se_sie.'),
    )
    module_l10n_se_sie_minimal = fields.Boolean(
        string=_('SIE Import (Minimal)'),
        help=_('Lightweight SIE import for accounts and balances. Installs l10n_se_sie_minimal.'),
    )

    # ==================================================================
    # 11. Document Management
    # ==================================================================
    module_account_attachment_directory = fields.Boolean(
        string=_('Document Directory'),
        help=_('Organize documents in structured directories. Installs account_attachment_directory.'),
    )
    module_account_move_directory = fields.Boolean(
        string=_('Journal Entry Directory'),
        help=_('Organize journal entry attachments. Installs account_move_directory.'),
    )

    # ==================================================================
    # Dependency Hints (onchange)
    # ==================================================================
    @api.onchange('mis_report_package')
    def _onchange_mis_report_package(self):
        """Set the correct module_* field based on dropdown selection."""
        self.module_l10n_se_mis_k2 = False
        self.module_l10n_se_mis_k3 = False
        self.module_l10n_se_mis_k2_filial = False
        self.module_l10n_se_mis_k2_forening = False
        self.module_l10n_se_mis_k2_handelsbolag = False
        self.module_l10n_se_mis_k3_koncern = False
        self.module_l10n_se_mis_kommun = False
        mapping = {
            'k2': 'module_l10n_se_mis_k2',
            'k3': 'module_l10n_se_mis_k3',
            'k2_filial': 'module_l10n_se_mis_k2_filial',
            'k2_forening': 'module_l10n_se_mis_k2_forening',
            'k2_handelsbolag': 'module_l10n_se_mis_k2_handelsbolag',
            'k3_koncern': 'module_l10n_se_mis_k3_koncern',
            'kommun': 'module_l10n_se_mis_kommun',
        }
        if self.mis_report_package and self.mis_report_package != 'none':
            setattr(self, mapping[self.mis_report_package], True)
            self.module_l10n_se_mis = True

    @api.onchange('module_account_invoice_ai_3way_match')
    def _onchange_ai_3way_match(self):
        if self.module_account_invoice_ai_3way_match:
            self.module_account_invoice_ai = True

    @api.onchange('module_account_mis_budget_forecast')
    def _onchange_mis_budget_forecast(self):
        if self.module_account_mis_budget_forecast:
            self.module_account_mis_budget = True

    @api.onchange('module_account_asset_lot_stock')
    def _onchange_asset_lot_stock(self):
        if self.module_account_asset_lot_stock:
            self.module_account_asset_change = True

    @api.onchange('module_account_asset_management_grant')
    def _onchange_asset_management_grant(self):
        if self.module_account_asset_management_grant:
            self.module_account_asset_change = True
