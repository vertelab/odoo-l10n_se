# Copyright 2026 Vertel Sverige AB (https://vertel.se)
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl.html).
"""Parses Bankgirot's error report (BGC Invoice, BGC Invoice 1.3.10 kap. 9).

Bankgirot reports **only errors**. The report carries `batchStatus`,
`sectionStatus` and `statuses/status` with a four character code:

* `VBxx` — file level: the whole file is rejected, nothing is read;
* `VSxx` — section level: every invoice in the section is rejected;
* `VDxx` — document level: that invoice is rejected.

`totalDocumentsPrinted` marks invoices sent to the printer: they are
`printed` and never counted as delivered (§7.4).

The report is kept as raw XML plus parsed rows, so a second read of the
same file changes nothing (task 7.5).
"""

import logging
import re

from odoo import _, api, fields, models
from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)

REPORT_STATES = [
    ('new', 'New'),
    ('parsed', 'Parsed'),
    ('error', 'Error'),
]

LEVEL_FILE = 'batch'
LEVEL_SECTION = 'section'
LEVEL_DOCUMENT = 'document'

# The code prefix tells the level (§10, kap. 12).
PREFIX_LEVEL = {
    'VB': LEVEL_FILE,
    'VS': LEVEL_SECTION,
    'VD': LEVEL_DOCUMENT,
}

_STATUS = re.compile(r'<status\b[^>]*\bcode="([^"]+)"[^>]*>(.*?)</status>',
                     re.S | re.I)


class L10nSeEfakturaReport(models.Model):
    _name = 'l10n_se_efaktura.report'
    _description = 'e-faktura Error Report'
    _inherit = ['mail.thread']
    _order = 'id desc'

    name = fields.Char(string="Name", required=True)
    connection_id = fields.Many2one(
        'l10n_se_efaktura.connection', string="Connection", index=True,
        ondelete='restrict')
    company_id = fields.Many2one(
        'res.company', string="Company", related='connection_id.company_id',
        store=True)
    file_name = fields.Char(string="File Name")
    batch_id = fields.Many2one(
        'l10n_se_efaktura.batch', string="File", index=True,
        ondelete='set null',
        help="The file the report is about, when it can be matched.")
    content = fields.Text(
        string="Report",
        help="The raw report file. Kept so the same file can be read "
             "twice without changing anything.")
    state = fields.Selection(
        REPORT_STATES, string="State", default='new', index=True)
    error = fields.Text(string="Error")
    parsed_at = fields.Datetime(string="Parsed At")
    rejected_count = fields.Integer(string="Rejected")
    printed_count = fields.Integer(string="Printed")
    status_ids = fields.One2many(
        'l10n_se_efaktura.report.status', 'report_id', string="Statuses")

    _sql_constraints = [
        ('connection_file_uniq', 'UNIQUE(connection_id, file_name)',
         'The same report file is read once per connection.'),
    ]

    # ── Parsing (task 7.1) ────────────────────────────────────────────

    def action_parse(self):
        for report in self:
            if report.parsed_at:
                # Task 7.5: the same file twice changes nothing.
                continue
            try:
                report._parse()
            except UserError as error:
                report.write({'state': 'error', 'error': str(error)})
                continue
        return True

    def _parse(self):
        """Read the levels and apply them (task 7.2)."""
        self.ensure_one()
        text = self.content or ''
        if not text.strip():
            raise UserError(_("The report file is empty."))
        statuses = []
        # File level: batchStatus/statuses/status
        batch_status = _section(text, 'batchStatus')
        for level, code, text_ in self._statuses_in(batch_status,
                                                    LEVEL_FILE):
            statuses.append((level, code, text_, None, None))
        # Section level: sectionStatus/statuses/status with section/@id
        for section_xml in re.findall(r'<section\b.*?</section>', text,
                                      re.S | re.I):
            section_id = _attribute(section_xml, 'id')
            section_status = _section(section_xml, 'sectionStatus')
            for level, code, text_ in self._statuses_in(section_status,
                                                        LEVEL_SECTION):
                statuses.append((level, code, text_, section_id, None))
            # Document level: document/@id with statuses/status
            for document_xml in re.findall(
                    r'<document\b.*?</document>', section_xml, re.S | re.I):
                document_id = _attribute(document_xml, 'id')
                for level, code, text_ in self._statuses_in(document_xml,
                                                            LEVEL_DOCUMENT):
                    statuses.append((level, code, text_, section_id,
                                     document_id))
        if not statuses:
            # Something was reported but there is no status: keep the
            # file so a human can look at it.
            raise UserError(_(
                "The report has no status codes; the file is kept "
                "unparsed."))
        printed = self._printed_count(text)
        lines = self.env['l10n_se_efaktura.report.status']
        for level, code, text_, section_id, document_id in statuses:
            lines |= lines.create({
                'report_id': self.id,
                'level': level,
                'code': code,
                'text': text_,
                'section_id': section_id,
                'document_id': document_id,
            })
        self.write({
            'state': 'parsed',
            'parsed_at': fields.Datetime.now(),
            'printed_count': printed,
        })
        self._apply()
        return lines

    def _statuses_in(self, xml_text, default_level):
        """`(level, code, text)` for every `<status code="...">text</status>`."""
        result = []
        for code, text in _STATUS.findall(xml_text or ''):
            code = (code or '').strip().upper()
            prefix = code[:2]
            level = PREFIX_LEVEL.get(prefix, default_level)
            result.append((level, code, _strip_tags(text).strip()))
        return result

    @staticmethod
    def _printed_count(text):
        """`totalDocumentsPrinted` at file or section level (task 7.4)."""
        total = 0
        for match in re.findall(
                r'<totalDocumentsPrinted>\s*(\d+)\s*</totalDocumentsPrinted>',
                text, re.I):
            total += int(match)
        return total

    # ── Fetching reports (task 7.5) ───────────────────────────────────

    @api.model
    def _cron_fetch_and_parse(self):
        """Fetch the reports, apply them and let the waiting window close."""
        for connection in self.env['l10n_se_efaktura.connection'].search([
                ('active', '=', True)]):
            try:
                self._fetch_for(connection)
            except UserError as error:
                _logger.info("e-faktura: fetch for %s: %s",
                             connection.display_name, error)
            self._close_waiting_window(connection)
        return True

    @api.model
    def _fetch_for(self, connection):
        """List the report directory and parse what has not been read."""
        if not connection._efaktura_can_transport():
            return self.env['l10n_se_efaktura.report']
        transport = self.env['l10n_se_efaktura.transport']
        names = transport.list_(connection) or []
        reports = self.env['l10n_se_efaktura.report']
        for name in names:
            if not str(name).lower().endswith(('.xml', '.txt')):
                continue
            if self.search_count([('connection_id', '=', connection.id),
                                  ('file_name', '=', name)]):
                continue
            data = transport.fetch(connection, name)
            report = self.create({
                'name': name,
                'connection_id': connection.id,
                'file_name': name,
                'content': data.decode('iso-8859-1', errors='replace')
                if isinstance(data, bytes) else data,
            })
            report.action_parse()
            reports |= report
        return reports

    @api.model
    def _close_waiting_window(self, connection):
        """Task 7.3: silence is acceptance after the waiting window.

        A file that was sent and got no report when the window has gone
        is `delivered`. Before the window closes it stays `sent`.
        """
        from datetime import timedelta
        window = connection.waiting_window_days or 2
        now = fields.Datetime.now()
        oldest = now - timedelta(days=window)
        deliveries = self.env['l10n_se_efaktura.delivery'].search([
            ('connection_id', '=', connection.id),
            ('status', '=', 'sent'),
            ('sent_at', '<=', oldest),
        ])
        for delivery in deliveries:
            delivery.write({
                'status': 'delivered',
                'delivered_at': now,
            })
        return deliveries

    # ── Applying it to the deliveries (task 7.2) ──────────────────────

    def _apply(self):
        """Status per invoice: VB → the whole file, VS → the section,
        VD → that invoice. Printed wins over rejected."""
        self.ensure_one()
        for status in self.status_ids:
            if status.level == LEVEL_FILE:
                # File level rejects everything in that file: use the
                # batch when it could be matched, otherwise everything
                # that is still waiting for an answer.
                if self.batch_id:
                    deliveries = self.batch_id.delivery_ids
                else:
                    deliveries = self.env['l10n_se_efaktura.delivery'].search([
                        ('connection_id', '=', self.connection_id.id),
                        ('status', 'in', ('sent', 'queued')),
                    ])
            elif status.level == LEVEL_SECTION:
                deliveries = self.env['l10n_se_efaktura.delivery'].search([
                    ('section_id', '=', status.section_id),
                    ('connection_id', '=', self.connection_id.id),
                ])
            else:
                deliveries = self.env['l10n_se_efaktura.delivery'].search([
                    ('document_id', '=', status.document_id),
                    ('connection_id', '=', self.connection_id.id),
                ])
            status.delivery_count = len(deliveries)
            for delivery in deliveries:
                delivery.write({
                    'status': 'rejected',
                    'error_code': status.code,
                    'error_text': status.text,
                    'error_level': status.level,
                    'rejected_at': fields.Datetime.now(),
                })
                delivery.move_id.message_post(body=_(
                    "e-faktura was rejected by Bankgirot (%(code)s): "
                    "%(text)s", code=status.code, text=status.text or ''))
        self._mark_printed()

    def _mark_printed(self):
        """Invoices that went to the printer are `printed`, never
        delivered (task 7.4)."""
        self.ensure_one()
        if not self.printed_count:
            return
        # `totalDocumentsPrinted` counts documents — mark the rejected
        # ones printed, which is what the manual says they are.
        rejected = self.env['l10n_se_efaktura.delivery'].search([
            ('connection_id', '=', self.connection_id.id),
            ('status', '=', 'rejected'),
            ('printed_at', '=', False),
        ], limit=self.printed_count)
        for delivery in rejected:
            delivery.write({
                'status': 'printed',
                'printed_at': fields.Datetime.now(),
            })
            delivery.move_id.message_post(body=_(
                "e-faktura was sent to the printer instead."))


class L10nSeEfakturaReportStatus(models.Model):
    _name = 'l10n_se_efaktura.report.status'
    _description = 'e-faktura Report Status'
    _order = 'id'

    report_id = fields.Many2one(
        'l10n_se_efaktura.report', string="Report", required=True,
        index=True, ondelete='cascade')
    level = fields.Selection(
        [(LEVEL_FILE, 'File'), (LEVEL_SECTION, 'Section'),
         (LEVEL_DOCUMENT, 'Document')],
        string="Level", required=True)
    code = fields.Char(string="Code", required=True)
    text = fields.Char(string="Text")
    section_id = fields.Char(string="Section")
    document_id = fields.Char(string="Document")
    delivery_count = fields.Integer(string="Invoices")


def _strip_tags(text):
    return re.sub(r'<[^>]+>', '', text or '')


def _section(xml_text, tag):
    """The first `<tag>...</tag>` inside `xml_text`."""
    match = re.search(r'<%s\b.*?</%s>' % (tag, tag), xml_text or '',
                      re.S | re.I)
    return match.group(0) if match else ''


def _attribute(xml_text, name):
    """The first `name="..."` on the opening tag of `xml_text`."""
    opening = (xml_text or '').split('>', 1)[0]
    match = re.search(r'\b%s="([^"]*)"' % re.escape(name), opening)
    return match.group(1) if match else ''
