# Copyright 2026 Vertel Sverige AB (https://vertel.se)
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl.html).
"""The recipient address and the registry outcome on the partner.

Design D6. The address is the internet bank address: bank identity and
personal identity number. A registry lookup never changes the address —
it only sets the outcome (`ja`/`nej`/`okänt`) with a timestamp and a
source.
"""

import logging
import re

from odoo import _, api, fields, models
from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)

REGISTRY_STATUSES = [
    ('ja', 'Yes'),
    ('nej', 'No'),
    ('okant', 'Unknown'),
]

REGISTRY_SOURCES = [
    ('own', 'Own notification register'),
    ('car', 'Central address register (CAR)'),
    ('manual', 'Set manually'),
]

REGISTRY_CHECKED_STATES = [
    ('ok', 'Verified'),
    ('not_verified', 'Not verified'),
]

_DIGITS = re.compile(r'[^0-9]')


class ResPartner(models.Model):
    _inherit = 'res.partner'

    invoice_sending_method = fields.Selection(
        selection_add=[('efaktura', 'via e-faktura')],
    )

    # ── The internet bank address (task 2.1) ──────────────────────────
    efaktura_bank_id = fields.Selection(
        selection='_efaktura_bank_selection', string="e-faktura Bank",
        company_dependent=True,
        help="The recipient's bank, from the bank identities in BGC "
             "Invoice 1.3.10 kap. 10.12.1.")
    efaktura_bank_code = fields.Char(
        string="e-faktura Bank Code", company_dependent=True,
        help="The clearing number (CLNR) of the bank. Filled in from the "
             "bank selection when empty.")
    efaktura_bank_name = fields.Char(
        string="e-faktura Bank Name", company_dependent=True,
        compute='_compute_efaktura_bank_name', store=True, readonly=False)
    efaktura_personnummer = fields.Char(
        string="e-faktura Personal Identity Number", company_dependent=True,
        help="12 digits (CCYYMMDDnnnn). Used in buyer/@id and in "
             "buyer/bankCustomer/identifier.")
    efaktura_address_verified = fields.Selection(
        REGISTRY_CHECKED_STATES, string="e-faktura Address",
        default='not_verified', company_dependent=True,
        help="Set to verified only when someone says so; a registry "
             "lookup does not change it.")

    # ── The registry outcome (task 2.2) ───────────────────────────────
    efaktura_registry_status = fields.Selection(
        REGISTRY_STATUSES, string="e-faktura Registry",
        company_dependent=True, copy=False, index=True,
        help="What the address register answered: ja, nej or okänt. "
             "`okänt` stops the send — it is never assumed to be `ja`.")
    efaktura_registry_checked_at = fields.Datetime(
        string="Registry Checked", company_dependent=True, copy=False,
        readonly=True)
    efaktura_registry_source = fields.Selection(
        REGISTRY_SOURCES, string="Registry Source",
        company_dependent=True, copy=False, readonly=True)

    @api.model
    def _efaktura_bank_selection(self):
        from .l10n_se_efaktura_connection import BANK_SELECTION
        return BANK_SELECTION

    @api.depends('efaktura_bank_id')
    def _compute_efaktura_bank_name(self):
        from .l10n_se_efaktura_connection import BANK_NAME_BY_ID
        for partner in self:
            partner.efaktura_bank_name = BANK_NAME_BY_ID.get(
                partner.efaktura_bank_id, False)

    @api.onchange('efaktura_bank_id')
    def _onchange_efaktura_bank_id(self):
        from .l10n_se_efaktura_connection import BANK_CODE_BY_ID
        if self.efaktura_bank_id:
            self.efaktura_bank_code = BANK_CODE_BY_ID.get(
                self.efaktura_bank_id, '')

    @api.model_create_multi
    def create(self, vals_list):
        from .l10n_se_efaktura_connection import BANK_CODE_BY_ID
        for vals in vals_list:
            if vals.get('efaktura_bank_id') and not vals.get(
                    'efaktura_bank_code'):
                vals['efaktura_bank_code'] = BANK_CODE_BY_ID.get(
                    vals['efaktura_bank_id'], '')
        return super().create(vals_list)

    # ── Deriving the address pieces ───────────────────────────────────

    def _efaktura_ssn_digits(self):
        """The personal identity number as 12 digits, or False."""
        self.ensure_one()
        digits = _DIGITS.sub('', self.efaktura_personnummer or '')
        return digits if len(digits) == 12 else False

    def _efaktura_bank_code_value(self):
        self.ensure_one()
        from .l10n_se_efaktura_connection import BANK_CODE_BY_ID
        code = _DIGITS.sub('', self.efaktura_bank_code or '')
        if not code and self.efaktura_bank_id:
            code = digits_only(BANK_CODE_BY_ID.get(self.efaktura_bank_id, ''))
        return code

    def _efaktura_address(self):
        """`(bank_id, bank_code, ssn)` — the parts of the address.

        Task 2.1: the address is complete when both the bank identity and
        the personal identity number are known.
        """
        self.ensure_one()
        ssn = self._efaktura_ssn_digits()
        bank_id = self.efaktura_bank_id or False
        bank_code = self._efaktura_bank_code_value()
        return bank_id, bank_code, ssn

    def _efaktura_has_address(self):
        """True when the recipient has an internet bank address (task 2.1)."""
        self.ensure_one()
        bank_id, bank_code, ssn = self._efaktura_address()
        return bool(bank_id and bank_code and ssn)

    # ── The registry lookup (tasks 2.2–2.5) ──────────────────────────

    def _efaktura_registry_is_fresh(self, validity_days, now=None):
        """A stored outcome older than the validity period is not used.

        Task 2.3: an old `ja` is looked up again, never reused as `ja`.
        """
        self.ensure_one()
        if not self.efaktura_registry_checked_at:
            return False
        if not validity_days:
            return True
        now = now or fields.Datetime.now()
        from datetime import timedelta
        oldest = now - timedelta(days=validity_days)
        return self.efaktura_registry_checked_at >= oldest

    def _efaktura_set_registry(self, status, source, now=None):
        """Store the outcome with a timestamp and its source."""
        self.ensure_one()
        self.sudo().write({
            'efaktura_registry_status': status,
            'efaktura_registry_source': source,
            'efaktura_registry_checked_at': now or fields.Datetime.now(),
        })
        return status

    def action_efaktura_registry_check(self):
        """The button: look the recipient up in the register."""
        for partner in self:
            partner._efaktura_registry_lookup()
        return True

    def _efaktura_registry_lookup(self, connection=None, now=None):
        """Look the recipient up, unless a fresh outcome is stored.

        Order: the company's own notification register, then the CAR
        adapter, then `okänt`. A lookup never touches the address.
        """
        self.ensure_one()
        company = connection.company_id if connection else self.env.company
        connection = connection or company._efaktura_connection()
        validity = connection.registry_validity_days if connection else 30
        if self._efaktura_registry_is_fresh(validity, now=now):
            return self.efaktura_registry_status
        if connection and connection.car_active:
            status = connection._efaktura_car_lookup(self)
            if status:
                return self._efaktura_set_registry(status, 'car', now=now)
        # The own notification register is a separate table: a partner is
        # in the register when an import created the row.
        row = self.env['l10n_se_efaktura.notification'].search([
            ('partner_id', '=', self.id),
            ('company_id', '=', company.id),
            ('state', '=', 'notified'),
        ], limit=1)
        if row:
            return self._efaktura_set_registry('ja', 'own', now=now)
        removed = self.env['l10n_se_efaktura.notification'].search([
            ('partner_id', '=', self.id),
            ('company_id', '=', company.id),
            ('state', '=', 'removed'),
        ], limit=1)
        if removed:
            return self._efaktura_set_registry('nej', 'own', now=now)
        return self._efaktura_set_registry('okant', 'own', now=now)


def digits_only(value):
    return _DIGITS.sub('', value or '')
