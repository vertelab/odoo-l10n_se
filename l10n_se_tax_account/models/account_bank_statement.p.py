# -*- coding: utf-8 -*-
# Copyright (C) 2024 Vertel Sverige AB
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

from odoo import fields, models, _
import logging

_logger = logging.getLogger(__name__)


class AccountBankStatement(models.Model):
    _inherit = 'account.bank.statement'

    skv_last_fetch = fields.Datetime(
        string=_('Last SKV Fetch'),
        readonly=True,
        help=_("When transactions were last fetched from Skatteverket."))

    skv_ocr_number = fields.Char(
        string=_('SKV OCR Number'),
        readonly=True,
        help=_("OCR number from the Skatteverket tax account API response."))
