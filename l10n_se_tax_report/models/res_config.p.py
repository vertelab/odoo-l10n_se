from odoo import fields, api, models, _
import logging
_logger = logging.getLogger(__name__)


class Company(models.Model):
    _inherit = 'res.company'
    ag_contact = fields.Many2many(comodel_name='res.partner',
        string=_('Arbetsgivare kontaktperson'),
        domain=[('is_company', '=', False)])
    agd_journal = fields.Many2one(comodel_name='account.journal',
        string=_('Arbetsgivardeklaration journal'))
    accounting_method = fields.Selection(
        selection=[('cash', 'Cash method'), ('invoice', 'Invoice method')],
        string=_('Redovisningsmetod'),
        help=_("Set the accounting method. Note that companies using the cash method "
             "must still select the invoice method in the final/closing period"))
    vat_declaration_frequency = fields.Selection(
        selection=[('month', 'Month'), ('quarter', 'Quarter'), ('year', 'Year')],
        string=_('Tax Declaration Frequency'),
        help=_("Length of the VAT declaration period."))
    vat_report_template_id = fields.Many2one(
        'account.report',
        string=_('VAT Report Template'),
        default=lambda self: self.env['account.report'].search(
            [('country_id.code', '=', 'SE'), ('name', '=', 'skatterapport')],
            limit=1).id,
        help=_("The account.report used for VAT declarations. Defaults to the "
             "Swedish tax report shipped by l10n_se."))
    pc_report_template_id = fields.Many2one(
        'account.report',
        string=_('Periodic Compilation Report Template'),
        default=lambda self: self.env['account.report'].search(
            [('country_id.code', '=', 'SE'),
             ('name', '=', 'Periodisk sammanställning')], limit=1).id,
        help=_("The account.report used for Periodic Compilation (EU sales list)."))
    pc_warn_supplied_goods_without_tax = fields.Boolean(
        string=_('Warn on EU sales without tax code'),
        default=True,
        help=_("Warn when a line credits 3106/3108 without a tax code. "
             "Box 35 of the periodic compilation is defined by the tax code "
             "VTEU — a line without a tax code can never reach the declaration."))

    # All SKV API fields moved to l10n_se_skatteverket_api/models/res_company.py


class ResConfigSettings(models.TransientModel):
    _inherit = 'res.config.settings'

    vat_declaration_frequency = fields.Selection(
        string=_('Tax Declaration Frequency'),
        help=_("Length of the VAT declaration period."),
        related='company_id.vat_declaration_frequency',
        readonly=False)

    accounting_method = fields.Selection(
        string=_('Redovisningsmetod'),
        help=_("Set the accounting method. Note that companies using the cash method "
             "must still select the invoice method in the final/closing period"),
        related='company_id.accounting_method',
        readonly=False)

    vat_report_template_id = fields.Many2one(
        'account.report',
        string=_('VAT Report Template'),
        help=_("Report used for VAT declarations."),
        related='company_id.vat_report_template_id',
        readonly=False)

    pc_report_template_id = fields.Many2one(
        'account.report',
        string=_('Periodic Compilation Report Template'),
        help=_("Report used for Periodic Compilation (EU sales list)."),
        related='company_id.pc_report_template_id',
        readonly=False)

    pc_warn_supplied_goods_without_tax = fields.Boolean(
        string=_('Warn on EU sales without tax code'),
        help=_("Warn when a line credits 3106/3108 without a tax code. "
             "Box 35 of the periodic compilation is defined by the tax code "
             "VTEU — a line without a tax code can never reach the declaration."),
        related='company_id.pc_warn_supplied_goods_without_tax',
        readonly=False)
