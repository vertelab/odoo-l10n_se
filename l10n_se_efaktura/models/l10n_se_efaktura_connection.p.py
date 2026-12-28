# Copyright 2026 Vertel Sverige AB (https://vertel.se)
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl.html).
"""The e-faktura connection: one per company and environment.

Design D2 and docs/efaktura-kontrakt.md. Test and production are two
connections: Bankgirot wants different seal keys and a different
`batch/@status` (C/T vs P), and a test file must never be mistaken for a
live one.
"""

import logging

from odoo import _, api, fields, models
from odoo.exceptions import ValidationError

_logger = logging.getLogger(__name__)

ENVIRONMENTS = [
    ('test', 'Test'),
    ('production', 'Production'),
]

# batch/@status (contract §2). Test files can be certified (C) — a
# certification run is still not production.
STATUS_MARKERS = [
    ('C', 'Certification'),
    ('T', 'Test'),
    ('P', 'Production'),
]

# `status_marker` is stored; the migration of an old value is not needed
# because the field is new with this module.

TRANSPORT_TYPES = [
    ('none', 'None (build only)'),
    ('sftp', 'SFTP'),
    ('ftps', 'FTPS'),
]

PAYMENT_METHODS = [
    ('BG', 'Bankgiro'),
    ('PG', 'Plusgiro'),
]

SEAL_METHODS = [
    ('hmac', 'HMAC SHA-256 (TK 00 / TK 99)'),
    ('nexus', 'Nexus Elektroniskt Sigill (TK 00 / TK 99)'),
]

# What to do with an invoice that cannot be delivered to the internet bank.
PRINT_POLICIES = [
    ('none', 'Do not use a printer'),
    ('printer', 'Send to the printer on file (printed)'),
]

# Bank identities for e-faktura internetbank (contract §9,
# BGC Invoice 1.3.10 kap. 10.12.1): (bank/@id, bank/@code, bank name).
# @id is the short name (ENAR), @code is the CLNR.
BANK_IDENTITIES = [
    ('OEB', '1200', 'Danske Bank'),
    ('SEB', '5000', 'SEB'),
    ('SHB', '6000', 'Handelsbanken'),
    ('SKB', '9150', 'Skandiabanken'),
    ('FSPA', '8000', 'Swedbank'),
    ('NB', '3000', 'Nordea'),
    ('LFB', '9020', 'Länsförsäkringar Bank'),
    ('ICA', '9270', 'ICA Banken'),
    ('SYD', '9570', 'Sparbanken Syd'),
    ('FRX', '9400', 'Forex Bank'),
    ('AAB', '2300', 'Ålandsbanken'),
    ('MARG', '9230', 'Marginalen Bank'),
    ('SVEA', '9660', 'Svea Bank'),
    ('KLAR', '9780', 'Klarna Bank'),
]

BANK_SELECTION = [(code, name) for code, __, name in BANK_IDENTITIES]
BANK_CODE_BY_ID = {code: clnr for code, clnr, __ in BANK_IDENTITIES}
BANK_NAME_BY_ID = {code: name for code, __, name in BANK_IDENTITIES}


class L10nSeEfakturaConnection(models.Model):
    _name = 'l10n_se_efaktura.connection'
    _description = 'e-faktura Connection'
    _order = 'company_id, environment, id'

    name = fields.Char(
        string="Name", compute='_compute_name', store=True)
    company_id = fields.Many2one(
        'res.company', string="Company", required=True, index=True,
        default=lambda self: self.env.company, ondelete='cascade')
    environment = fields.Selection(
        ENVIRONMENTS, string="Environment", required=True,
        default='test', index=True,
        help="Test and production are two connections: Bankgirot wants "
             "separate seal keys and separate batch/@status.")
    active = fields.Boolean(
        default=True,
        help="Only an active connection makes the sending method applicable.")
    status_marker = fields.Selection(
        STATUS_MARKERS, string="Batch Status", required=True,
        compute='_compute_status_marker', store=True, readonly=False,
        precompute=True,
        help="`batch/@status` in the file: C (certification), T (test) or "
             "P (production). Test defaults to T, production to P.")

    # ── The agreement ─────────────────────────────────────────────────
    agreement_bgnr = fields.Char(
        string="Agreement Bankgiro", size=10,
        help="Avtalsbankgironummer, 10 digits without hyphens. It goes into "
             "batchDetails/bgnr and documentDetails/originatorBgnr.")
    customer_no = fields.Char(
        string="Customer Number",
        help="The customer number at Bankgirot/banken.")

    # ── Seal (change protection) ──────────────────────────────────────
    seal_method = fields.Selection(
        SEAL_METHODS, string="Seal Method", required=True, default='hmac',
        help="HMAC SHA-256 uses a 32 character key and only seal "
             "deliveries; Nexus uses 36 digits including a check digit.")
    seal_key = fields.Char(
        string="Seal Key",
        groups='l10n_se_efaktura.group_efaktura_connection_manager',
        help="The seal key (sigillnyckel). Ordered from the bank; it can "
             "only be printed once. Without it no file is sent.")
    seal_signed_externally = fields.Boolean(
        string="Signed by BgCom",
        groups='l10n_se_efaktura.group_efaktura_connection_manager',
        help="The file is signed electronically by BgCom (the "
             "communication supplier) instead of being sealed here.")

    # ── Payment account on the invoice ────────────────────────────────
    payment_method = fields.Selection(
        PAYMENT_METHODS, string="Account Type", required=True, default='BG',
        help="Which account type to put in seller/accounts/account.")
    account = fields.Char(
        string="Payment Account",
        help="Bankgiro or plusgiro number, 10 digits without hyphens.")

    # ── Print policy ──────────────────────────────────────────────────
    print_policy = fields.Selection(
        PRINT_POLICIES, string="Missing Address", default='none',
        help="What Bankgirot does when the recipient cannot be reached. "
             "A printed invoice is marked `printed` and never e-delivered.")

    # ── Transport (SFTP/FTPS) ─────────────────────────────────────────
    transport_type = fields.Selection(
        TRANSPORT_TYPES, string="Transport", default='none', required=True,
        help="SFTP or FTPS. Connect:Direct, BgCom and BgLink are agreed "
             "alternatives and are not built.")
    transport_host = fields.Char(string="Host")
    transport_port = fields.Integer(string="Port", default=22)
    transport_user = fields.Char(string="User")
    transport_password = fields.Char(
        string="Password",
        groups='l10n_se_efaktura.group_efaktura_connection_manager')
    transport_path = fields.Char(
        string="Remote Path", default='/',
        help="Where the outgoing files are put and the reports are read.")
    transport_host_key = fields.Char(
        string="Host Key",
        groups='l10n_se_efaktura.group_efaktura_connection_manager')

    # ── Central address register (CAR) adapter ────────────────────────
    car_endpoint = fields.Char(
        string="CAR Endpoint",
        help="The endpoint the bank or technical partner gave you. There is "
             "no public CAR API, so nothing is called until this is set.")
    car_token = fields.Char(
        string="CAR Token",
        groups='l10n_se_efaktura.group_efaktura_connection_manager')
    car_active = fields.Boolean(
        string="CAR Configured", compute='_compute_car_active',
        help="A lookup is only made when the adapter is configured.")
    registry_validity_days = fields.Integer(
        string="Registry Validity (days)", default=30,
        help="How long a stored registry outcome is valid. Older outcomes "
             "are looked up again before anything is sent.")

    # ── Batch sizes and the waiting window ────────────────────────────
    batch_max_documents = fields.Integer(
        string="Max Documents per File", default=500,
        help="Split into a new file above this (the recommended file size "
             "is 60 MB).")
    batch_max_bytes = fields.Integer(
        string="Max File Size (bytes)", default=60_000_000,
        help="Split into a new file above this size.")
    waiting_window_days = fields.Integer(
        string="Waiting Window (days)", default=2,
        help="Bankgirot reports only errors. A file with no report after "
             "this many days is accepted (silence is acceptance).")

    batch_ids = fields.One2many(
        'l10n_se_efaktura.batch', 'connection_id', string="Files")
    delivery_ids = fields.One2many(
        'l10n_se_efaktura.delivery', 'connection_id', string="Deliveries")

    _sql_constraints = [
        ('company_environment_uniq', 'UNIQUE(company_id, environment)',
         'A company can have one e-faktura connection per environment.'),
    ]

    @api.depends('company_id', 'environment')
    def _compute_name(self):
        for connection in self:
            connection.name = '%s (%s)' % (
                connection.company_id.name or '',
                dict(ENVIRONMENTS).get(connection.environment, ''))

    @api.depends('environment')
    def _compute_status_marker(self):
        for connection in self:
            connection.status_marker = (
                'P' if connection.environment == 'production' else 'T')

    @api.depends('car_endpoint', 'car_token')
    def _compute_car_active(self):
        for connection in self:
            connection.car_active = bool(
                connection.car_endpoint and connection.car_token)

    @api.constrains('agreement_bgnr')
    def _check_agreement_bgnr(self):
        for connection in self:
            value = (connection.agreement_bgnr or '').strip()
            if value and not (len(value) == 10 and value.isdigit()):
                raise ValidationError(_(
                    "The agreement Bankgiro must be 10 digits without "
                    "hyphens."))

    @api.constrains('account', 'payment_method')
    def _check_account(self):
        for connection in self:
            value = (connection.account or '').strip()
            if not value:
                continue
            digits = value.replace('-', '').replace(' ', '')
            if not digits.isdigit() or len(digits) > 10:
                raise ValidationError(_(
                    "The payment account is at most 10 digits without "
                    "hyphens (it is zero filled to 10 in the file)."))

    @api.constrains('seal_method', 'seal_key')
    def _check_seal_key(self):
        for connection in self:
            key = connection.seal_key or ''
            if not key:
                continue
            if connection.seal_method == 'hmac' and len(key) != 32:
                raise ValidationError(_(
                    "The HMAC seal key is 32 characters (36 digits is the "
                    "Nexus seal key)."))
            if connection.seal_method == 'nexus' and not (
                    len(key) == 36 and key.isdigit()):
                raise ValidationError(_(
                    "The Nexus seal key is 36 digits including a check "
                    "digit."))

    # ── Blueprint ─────────────────────────────────────────────────────

    def _efaktura_has_seal(self):
        """A file is only sent when it is change-protected (D5)."""
        self.ensure_one()
        return bool(self.seal_key or self.seal_signed_externally)

    def _efaktura_can_transport(self):
        self.ensure_one()
        if self.transport_type == 'none':
            return False
        return bool(self.transport_host and self.transport_user)

    def _efaktura_account(self):
        """The payment account as 10 digits, zero filled (contract §1)."""
        self.ensure_one()
        digits = (self.account or '').replace('-', '').replace(' ', '')
        digits = ''.join(ch for ch in digits if ch.isdigit())
        return digits.zfill(10) if digits else ''

    def _efaktura_agreement_bgnr(self):
        """The agreement Bankgiro as 10 digits, zero filled."""
        self.ensure_one()
        digits = ''.join(ch for ch in (self.agreement_bgnr or '')
                         if ch.isdigit())
        return digits.zfill(10) if digits else ''

    def _efaktura_take_documents(self):
        """How many documents this connection wants in one file."""
        self.ensure_one()
        return self.batch_max_documents or 500
