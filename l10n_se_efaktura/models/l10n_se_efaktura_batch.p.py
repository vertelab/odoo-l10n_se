# Copyright 2026 Vertel Sverige AB (https://vertel.se)
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl.html).
"""One file (a batch) of queued invoices, built and sent (design D4).

The queue is the `queued` deliveries of the connection. A cron (or the
"Build and send" button) takes them, splits them into files of at most
`batch_max_documents` documents / `batch_max_bytes` bytes, builds the XML,
seals it, stores the bytes and the hash and hands it to the transport.
"""

import base64
import hashlib
import logging

from odoo import _, api, fields, models
from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)

BATCH_STATES = [
    ('draft', 'Draft'),
    ('built', 'Built'),
    ('sent', 'Sent'),
    ('error', 'Error'),
]


class L10nSeEfakturaBatch(models.Model):
    _name = 'l10n_se_efaktura.batch'
    _description = 'e-faktura File'
    _inherit = ['mail.thread']
    _order = 'create_date desc, id desc'

    name = fields.Char(
        string="File Name", compute='_compute_name', store=True)
    connection_id = fields.Many2one(
        'l10n_se_efaktura.connection', string="Connection", required=True,
        index=True, ondelete='restrict')
    company_id = fields.Many2one(
        'res.company', string="Company", related='connection_id.company_id',
        store=True)
    environment = fields.Selection(
        related='connection_id.environment', store=True)
    status_marker = fields.Selection(
        related='connection_id.status_marker', string="Batch Status",
        readonly=True)
    state = fields.Selection(
        BATCH_STATES, string="State", default='draft', index=True)
    content = fields.Binary(
        string="File", attachment=True,
        help="The exact bytes that were (or will be) sent — ISO-8859-1, "
             "sealed.")
    file_name = fields.Char(string="File Name on Disk")
    file_hash = fields.Char(string="File Hash", index=True)
    file_size = fields.Integer(string="Size")
    document_count = fields.Integer(string="Documents")
    section_count = fields.Integer(string="Sections")
    delivery_ids = fields.One2many(
        'l10n_se_efaktura.delivery', 'batch_id', string="Deliveries")
    sent_at = fields.Datetime(string="Sent At")
    error = fields.Text(string="Error")

    @api.depends('file_name', 'connection_id')
    def _compute_name(self):
        for batch in self:
            batch.name = batch.file_name or _("File %s") % batch.id

    # ── The queue ─────────────────────────────────────────────────────

    @api.model
    def _queued_deliveries(self, connection, limit=None):
        """Queued deliveries of one connection, oldest first."""
        domain = [('connection_id', '=', connection.id),
                  ('status', '=', 'queued')]
        return self.env['l10n_se_efaktura.delivery'].search(
            domain, order='id', limit=limit)

    @api.model
    def build_and_send(self, connection):
        """Take what is queued, split into files, build, seal and send."""
        deliveries = self._queued_deliveries(connection)
        if not deliveries:
            return self.env['l10n_se_efaktura.batch']
        batches = self.env['l10n_se_efaktura.batch']
        for chunk in self._split(deliveries, connection):
            batch = self._build_one(connection, chunk)
            if batch:
                batches |= batch
        return batches

    def _split(self, deliveries, connection):
        """Split the queue (task 4.6, design D4).

        At most `batch_max_documents` documents per file and at most
        `batch_max_bytes`; a group is never split within a document type
        if it can be avoided, because a section holds one type.
        """
        limit = connection._efaktura_take_documents()
        size_limit = connection.batch_max_bytes or 60_000_000
        current = self.env['l10n_se_efaktura.delivery']
        current_size = 0
        for delivery in deliveries:
            estimate = self._estimate_size(delivery.move_id)
            if current and (len(current) >= limit
                            or current_size + estimate > size_limit):
                yield current
                current = self.env['l10n_se_efaktura.delivery']
                current_size = 0
            current |= delivery
            current_size += estimate
        if current:
            yield current

    @staticmethod
    def _estimate_size(move):
        """A rough estimate for the split decision."""
        return 2000 + 400 * len(move.invoice_line_ids)

    def _build_one(self, connection, deliveries):
        """Build one file, store the payload, mark the deliveries."""
        builder = self.env['l10n_se_efaktura.builder']
        documents = deliveries.mapped('move_id')
        try:
            data, file_hash = builder.build(connection, deliveries)[:2]
        except UserError as error:
            for delivery in deliveries:
                delivery.write({
                    'status': 'rejected',
                    'error_code': 'BUILD',
                    'error_text': str(error),
                    'error_level': 'transport',
                })
            raise
        batch = self.create({
            'connection_id': connection.id,
            'state': 'built',
            'content': base64.b64encode(data),
            'file_name': self._file_name(connection),
            'file_hash': file_hash,
            'file_size': len(data),
            'document_count': len(documents),
            'section_count': len({builder.document_type(m)
                                  for m in documents}),
        })
        # One delivery per invoice carries the file hash and the ids.
        builder = self.env['l10n_se_efaktura.builder']
        section_ids = {}
        for delivery in deliveries:
            document_id = builder.document_id_of(delivery.move_id)
            document_type = builder.document_type(delivery.move_id)
            section_ids.setdefault(
                document_type,
                builder.section_id(connection, document_type,
                                   1 + len(section_ids)))
            delivery.write({
                'batch_id': batch.id,
                'section_id': section_ids[document_type],
                'document_id': document_id,
                'document_type': document_type,
                'file_hash': file_hash,
            })
        return batch

    @api.model
    def _file_name(self, connection):
        """A name Bankgirot accepts: company, environment and time."""
        stamp = fields.Datetime.now().strftime('%Y%m%d%H%M%S')
        return 'efaktura_%s_%s_%s.xml' % (
            connection.company_id.id, connection.environment, stamp)

    # ── Send ──────────────────────────────────────────────────────────

    def action_send(self):
        """Send the built file over the transport (task 6.1)."""
        for batch in self:
            batch._send_one()
        return True

    def _send_one(self):
        self.ensure_one()
        connection = self.connection_id
        if not connection._efaktura_has_seal():
            raise UserError(_(
                "The connection %s has no seal key. A file without change "
                "protection is never sent.", connection.display_name))
        if not connection._efaktura_can_transport():
            raise UserError(_(
                "The connection %s has no transport configured "
                "(SFTP/FTPS), so the file cannot be sent.",
                connection.display_name))
        transport = self.env['l10n_se_efaktura.transport']
        try:
            transport.send(connection, self.file_name, self.content)
        except Exception as error:  # noqa: BLE001 - shown on the file
            self.write({'state': 'error', 'error': str(error)})
            self.delivery_ids.write({
                'error_code': 'TRANSPORT',
                'error_text': str(error),
                'error_level': 'transport',
            })
            raise
        now = fields.Datetime.now()
        self.write({'state': 'sent', 'sent_at': now})
        self.delivery_ids.write({
            'status': 'sent',
            'sent_at': now,
            'attempt_count': 1,
        })
        self.message_post(body=_("File sent to Bankgirot (%s).",
                                 self.file_name))
        return True

    @api.model
    def _cron_process(self):
        """The cron: build and send for every connection with queued work.

        One file per connection and run; the waiting window and the reports
        are handled by the report cron.
        """
        for connection in self.env['l10n_se_efaktura.connection'].search([
                ('active', '=', True)]):
            queued = self._queued_deliveries(connection, limit=1)
            if not queued:
                continue
            try:
                batches = self.build_and_send(connection)
                for batch in batches:
                    if batch.state == 'built' and connection._efaktura_can_transport():
                        batch._send_one()
            except UserError as error:
                _logger.info("e-faktura: %s: %s",
                             connection.display_name, error)
        return True

    def action_retry(self):
        """Resend the same bytes after a transport error (payload stored)."""
        for batch in self:
            if batch.state != 'error':
                continue
            batch._send_one()
        return True
