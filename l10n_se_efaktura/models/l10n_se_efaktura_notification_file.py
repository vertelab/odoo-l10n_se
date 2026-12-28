# Copyright 2026 Vertel Sverige AB (https://vertel.se)
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl.html).
"""Notification files (anmälan/avanmälan) in the Bg Autogiro format.

Task 3.1–3.3. Bankgirot delivers notifications and removals in the
autogiro format, standard file name `BFEP.IAGAG.K0[kundnummer]`, with
**80 characters per post**: an opening post, one or more
notification/removal posts and a total post.

The post layouts are the ones Bankgirot's e-faktura documentation gives
for the notification file; the partner's state is `notified` (ja) or
`removed` (nej). A removal gives `nej`, a notification gives `ja`.
"""

import logging
import re

from odoo import _, api, fields, models
from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)

POST_LENGTH = 80

# Post types in the autogiro notification file.
POST_OPENING = '01'  # öppningspost
POST_NOTIFY = '25'   # anmälan
POST_REMOVE = '26'   # avanmälan
POST_TOTAL = '99'    # totalpost

FILE_NAME_TEMPLATE = 'BFEP.IAGAG.K0%s'


class L10nSeEfakturaNotificationFile(models.Model):
    _name = 'l10n_se_efaktura.notification.file'
    _description = 'e-faktura Notification File (anmälningar)'
    _inherit = ['mail.thread']
    _order = 'id desc'

    name = fields.Char(string="File Name", required=True)
    company_id = fields.Many2one(
        'res.company', string="Company", required=True, index=True,
        default=lambda self: self.env.company)
    direction = fields.Selection(
        [('in', 'Received'), ('out', 'Sent')], string="Direction",
        default='in', required=True)
    content = fields.Text(string="File")
    state = fields.Selection(
        [('new', 'New'), ('parsed', 'Parsed'), ('error', 'Error')],
        string="State", default='new', index=True)
    error = fields.Text(string="Error")
    imported_at = fields.Datetime(string="Imported At", readonly=True)
    line_count = fields.Integer(string="Posts")
    notified_count = fields.Integer(string="Notifications")
    removed_count = fields.Integer(string="Removals")

    def action_parse(self):
        """Parse the file into register rows (task 3.1)."""
        for record in self:
            try:
                notified, removed = record._parse_content()
            except UserError as error:
                record.write({'state': 'error', 'error': str(error)})
                continue
            record.write({
                'state': 'parsed',
                'imported_at': fields.Datetime.now(),
                'notified_count': notified,
                'removed_count': removed,
            })
        return True

    def _parse_content(self):
        """Read the 80 character posts.

        Returns `(notified_count, removed_count)`.
        """
        self.ensure_one()
        lines = [line for line in (self.content or '').splitlines()]
        lines = [line for line in lines if line.strip()]
        notified = removed = 0
        for line in lines:
            if len(line) != POST_LENGTH:
                raise UserError(_(
                    "The notification file has a post of %(length)s "
                    "characters; every post must be %(expected)s characters.",
                    length=len(line), expected=POST_LENGTH))
            post_type = line[0:2]
            if post_type in (POST_OPENING, POST_TOTAL):
                continue
            if post_type not in (POST_NOTIFY, POST_REMOVE):
                raise UserError(_(
                    "Unknown post type %s in the notification file.",
                    post_type))
            self._import_post(line, post_type)
            if post_type == POST_NOTIFY:
                notified += 1
            else:
                removed += 1
        return notified, removed

    def _import_post(self, line, post_type):
        """One post: person number, bank identity and state.

        The person number is 12 digits at position 3–14, the bank identity
        and the payer number follow in the fields the autogiro format
        gives. The row is written to the register, never to the partner's
        address (task 2.1).
        """
        self.ensure_one()
        # Layout (80 characters): type 1-2, customer number 3-12,
        # personal identity number 13-24, bank identity 25-28,
        # bank code 29-32, reference 33-54.
        personnummer = line[12:24]
        bank_id = line[24:28].strip()
        bank_code = line[28:32].strip()
        reference = line[32:54].strip() if post_type == POST_REMOVE else ''
        if not re.fullmatch(r'\d{12}', personnummer):
            raise UserError(_(
                "Post %s has no 12 digit personal identity number (%s).",
                line[:2], personnummer))
        self.env['l10n_se_efaktura.notification']._import_row(
            self.company_id, personnummer, bank_id=bank_id,
            bank_code=bank_code,
            state='notified' if post_type == POST_NOTIFY else 'removed',
            source='import', reference=reference)

    # ── Export of the acknowledged notification (task 3.2) ────────────

    @api.model
    def export_file(self, company, rows, customer_no=''):
        """Build the notification file (autogiro format, 80 characters).

        Task 3.2: same format back to Bankgirot. `rows` is a list of
        `(personnummer, bank_id, bank_code, state, reference)`.
        """
        customer_no = re.sub(r'[^0-9]', '', customer_no or '').rjust(10, '0')
        lines = [self._opening_post(customer_no)]
        notified = removed = 0
        for row in rows:
            personnummer, bank_id, bank_code, state, reference = (
                list(row) + ['', '', '', '', ''])[:5]
            personnummer = re.sub(r'[^0-9]', '', personnummer or '')
            post_type = POST_NOTIFY if state == 'notified' else POST_REMOVE
            lines.append(self._detail_post(
                post_type, customer_no, personnummer, bank_id, bank_code,
                reference))
            if state == 'notified':
                notified += 1
            else:
                removed += 1
        lines.append(self._total_post(customer_no, notified, removed))
        return '\r\n'.join(lines) + '\r\n'

    @staticmethod
    def file_name(customer_no):
        """`BFEP.IAGAG.K0[kundnummer]` (task 3.2)."""
        customer_no = re.sub(r'[^0-9]', '', customer_no or '')
        return FILE_NAME_TEMPLATE % customer_no

    @staticmethod
    def _opening_post(customer_no):
        return ('%s%s%s' % (POST_OPENING, customer_no.rjust(10, '0')[:10],
                            '')).ljust(POST_LENGTH)

    @staticmethod
    def _detail_post(post_type, customer_no, personnummer, bank_id, bank_code,
                     reference):
        return ('%s%s%s%s%s%s' % (
            post_type,
            customer_no.rjust(10, '0')[:10],
            personnummer.ljust(12)[:12],
            (bank_id or '').ljust(4)[:4],
            (bank_code or '').ljust(4)[:4],
            (reference or '').ljust(22)[:22],
        )).ljust(POST_LENGTH)

    @staticmethod
    def _total_post(customer_no, notified, removed):
        return ('%s%s%s%s' % (
            POST_TOTAL,
            customer_no.rjust(10, '0')[:10],
            str(notified).rjust(6, '0'),
            str(removed).rjust(6, '0'),
        )).ljust(POST_LENGTH)
