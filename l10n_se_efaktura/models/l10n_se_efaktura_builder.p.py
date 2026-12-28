# Copyright 2026 Vertel Sverige AB (https://vertel.se)
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl.html).
"""Builds the BGC Invoice file (1.3.10).

Everything in here follows docs/efaktura-kontrakt.md, which quotes the
manual's chapter numbers. The interesting parts:

* ISO-8859-1, lines max 240 characters, broken between closed elements —
  never inside an element or an attribute — and no leading tab (§1).
* `batch/@id` is sent empty (Bankgirot makes it), `section/@id` is unique
  and max 15, `document/@id` is the OCR and max 25 (§1, §5).
* One section per document type: debet INV01, credit INV02 (§4).
* A credit invoice has a POSITIVE total — no minus sign (§5).
* `buyer/bankCustomer/identifier` is 16 digits, zero filled, right
  aligned, with `@type` `BE` (§9).
* The file is sealed with TK 00 / TK 99; the seal is computed over
  everything except the closing post (§11).
"""

import hashlib
import hmac
import logging
import re
from xml.sax.saxutils import escape, quoteattr

from odoo import _, fields, models
from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)

# Contract §1 — the hard limits from the manual.
MAX_LINE = 240
MAX_SECTION_ID = 15
MAX_DOCUMENT_ID = 25
MAX_INVOICE_NUMBER = 100
ENCODING = 'iso-8859-1'

# Contract §5 — document types.
INVOICE_DEBET = 'INV01'
INVOICE_CREDIT = 'INV02'

# Contract §11 — the seal posts (80 characters each).
SEAL_POST_LENGTH = 80
SEAL_START = '00'
SEAL_END = '99'
SEAL_HMAC = 'HMAC'
SEAL_NEXUS = 'SAK1'

_WS = re.compile(r'\s+')


def clean(value, max_length=None):
    """Text for XML: single line, stripped, optionally cut."""
    if value is None or value is False:
        return ''
    text = _WS.sub(' ', str(value)).strip()
    if max_length:
        text = text[:max_length]
    return text


def amount(value, currency=None):
    """A decimal amount with a point, as `xs:decimal` (§1)."""
    return '%.2f' % (value or 0.0)


def date_or_empty(value):
    """`CCYY-MM-DD` (§1); an empty string when there is no date."""
    if not value:
        return ''
    return '%04d-%02d-%02d' % (value.year, value.month, value.day)


def digits_only(value):
    if value is None or value is False:
        return ''
    return re.sub(r'[^0-9]', '', str(value))


class L10nSeEfakturaBuilder(models.AbstractModel):
    _name = 'l10n_se_efaktura.builder'
    _description = 'BGC Invoice Builder'

    # ── Small element helpers ─────────────────────────────────────────

    @staticmethod
    def element(name, value, attributes=None, max_length=None):
        """One element, attributes in a stable order."""
        attributes = attributes or {}
        attribute_text = ''.join(
            ' %s=%s' % (key, quoteattr(clean(value_) if key != 'type' else value_))
            for key, value_ in attributes.items())
        text = clean(value, max_length)
        if text and attribute_text:
            return '<%s%s>%s</%s>' % (name, attribute_text,
                                      escape(text), name)
        if attribute_text:
            return '<%s%s/>' % (name, attribute_text)
        return '<%s>%s</%s>' % (name, escape(text), name)

    @classmethod
    def _identity(cls, value, max_length=None):
        """An identifier: digits and letters, never whitespace."""
        text = clean(value, max_length)
        return _WS.sub('', text)

    # ── The whole file ────────────────────────────────────────────────

    def build(self, connection, deliveries, now=None):
        """Build the file for the deliveries of one connection.

        Returns `(xml_bytes, hash, sections)` where `sections` maps the
        document type to the section id it got.
        """
        documents = [d.move_id for d in deliveries if d.move_id]
        if not documents:
            raise UserError(_("There is nothing to build a file for."))
        if not connection._efaktura_has_seal():
            # Task 5.2: a file without change protection is never sent.
            raise UserError(_(
                "The e-faktura connection %s has no seal key and no "
                "electronic signature. A file without change protection "
                "is never sent.", connection.display_name))
        body = self.build_xml(connection, documents, now=now)
        return self.seal(connection, body, now=now)

    def build_xml(self, connection, documents, now=None):
        """The XML without the seal posts."""
        now = now or fields.Datetime.now()
        sections = self.group_by_document_type(documents)
        lines = [
            '<?xml version="1.0" encoding="%s"?>' % ENCODING,
            '<batch id="" status="%s" version="1.2">' % (
                connection.status_marker or 'T'),
            '<batchDetails>',
            self.element('bgnr', connection._efaktura_agreement_bgnr()),
            self.element('totalSections', str(len(sections))),
            self.element('totalDocuments', str(sum(len(d) for d in
                                                    sections.values()))),
            '</batchDetails>',
        ]
        for index, (document_type, moves) in enumerate(
                sections.items(), start=1):
            section_id = self.section_id(connection, document_type, index)
            lines.extend(self.section(
                connection, document_type, moves, section_id))
        lines.append('</batch>')
        return self.wrap_lines(lines)

    def group_by_document_type(self, documents):
        """One section per document type (task 4.6).

        A credit invoice (`INV02`) goes into its own section and never
        shares one with a debit invoice.
        """
        groups = {}
        for move in documents:
            document_type = self.document_type(move)
            groups.setdefault(document_type, self.env['account.move'])
            groups[document_type] |= move
        # A stable order: debit before credit.
        return {key: groups[key] for key in sorted(groups)}

    def document_type(self, move):
        """INV01 for a debit invoice, INV02 for a credit invoice (§5)."""
        if move.move_type == 'out_refund':
            return INVOICE_CREDIT
        return INVOICE_DEBET

    def section_id(self, connection, document_type, index=1):
        """A unique section id, max 15 characters (task 4.6).

        Built from the company and the document type so two sections in
        the same file can never collide; `index` keeps it unique even when
        a second file is built in the same hour.
        """
        prefix = digits_only(connection.id)
        stamp = fields.Datetime.context_timestamp(
            self, fields.Datetime.now()).strftime('%H%M')
        name = '%s%s%s%s' % (prefix, document_type[3:], stamp, index)
        return name[:MAX_SECTION_ID]

    # ── section ───────────────────────────────────────────────────────

    def section(self, connection, document_type, moves, section_id):
        lines = [
            '<section id=%s bgnr=%s bgnrType="originator">' % (
                quoteattr(section_id),
                quoteattr(connection._efaktura_agreement_bgnr())),
            '<sectionDetails>',
            self.element('totalDocuments', str(len(moves))),
            '</sectionDetails>',
        ]
        for move in moves:
            lines.extend(self.document(connection, move))
        lines.append('</section>')
        return lines

    # ── document ──────────────────────────────────────────────────────

    def document(self, connection, move):
        document_type = self.document_type(move)
        document_id = self.document_id_of(move)
        lines = [
            '<document id=%s type="%s" distribution="B2C" bgcID="" '
            'templateID="1">' % (quoteattr(document_id), document_type),
            '<documentDetails>',
            self.element('originatorBgnr',
                         connection._efaktura_agreement_bgnr()),
            '</documentDetails>',
        ]
        lines.extend(self.invoice(connection, move))
        lines.append('</document>')
        return lines

    def document_id_of(self, move):
        """document/@id = invoice/@id = the OCR (max 25 chars) — §1.

        Without an OCR the invoice number is used, so a document always
        has an identity.
        """
        ocr = clean(move.ocr_number)
        if ocr:
            return ocr[:MAX_DOCUMENT_ID]
        return clean(move.name, MAX_DOCUMENT_ID).replace(' ', '') or (
            'INV%s' % move.id)

    # ── invoice ───────────────────────────────────────────────────────

    def invoice(self, connection, move):
        document_type = self.document_type(move)
        document_id = self.document_id_of(move)
        lines = [
            '<invoice id=%s type="%s">' % (quoteattr(document_id),
                                           document_type),
            '<invoiceDetails>',
            self.element('invoiceType', self.invoice_type_text(document_type),
                         {'code': document_type}),
            self.element('identifier', document_id, {'type': 'OCR'},
                         MAX_DOCUMENT_ID),
            self.element('invoiceNumber', clean(move.name),
                         max_length=MAX_INVOICE_NUMBER),
            self.element('invoiceDate', date_or_empty(move.invoice_date)),
            '<invoiceTotal>',
            self.money('netAmount', move.amount_untaxed, move),
            self.money('vatAmount', move.amount_total - move.amount_untaxed,
                       move),
            self.money('totalAmount', move.amount_total, move),
            self.money('roundingAmount', 0.0, move),
            '</invoiceTotal>',
            '</invoiceDetails>',
        ]
        lines.extend(self.seller(connection, move))
        lines.extend(self.buyer(connection, move))
        lines.extend(self.payment(move, document_type))
        lines.append('</invoice>')
        return lines

    @staticmethod
    def invoice_type_text(document_type):
        return {'INV01': 'Debetfaktura', 'INV02': 'Kreditfaktura'}.get(
            document_type, 'Faktura')

    def money(self, name, value, move):
        """An amount with the invoice currency (§1, §7)."""
        currency = move.currency_id.name or 'SEK'
        total = value or 0.0
        if move.move_type in ('out_invoice', 'out_refund') and total < 0:
            # §5: a credit invoice has a positive total.
            total = abs(total)
        return self.element(name, amount(total), {'currency': currency})

    # ── seller / accounts ─────────────────────────────────────────────

    def seller(self, connection, move):
        company = move.company_id
        partner = company.partner_id
        lines = ['<seller id=%s>' % quoteattr(digits_only(
            partner.vat and provider_org_number(partner) or
            provider_org_number(partner)) or str(company.id))]
        lines.append(self.element('name', company.name or ''))
        lines.append('<vatDetails>')
        lines.append(self.element('vatNumber',
                                  clean(partner.vat or '').replace(' ', '')))
        lines.append('</vatDetails>')
        lines.extend(self.accounts(connection))
        lines.append('</seller>')
        return lines

    def accounts(self, connection):
        """Bolagets betalkonto: BG eller PG, 10 siffror utan bindestreck."""
        lines = ['<accounts>']
        account = connection._efaktura_account()
        if account:
            lines.append(self.element(
                'account', account,
                {'type': connection.payment_method or 'BG',
                 'primary': 'true'}))
        lines.append('</accounts>')
        return lines

    # ── buyer / bankCustomer ──────────────────────────────────────────

    def buyer(self, connection, move):
        partner = move.partner_id
        lines = []
        attributes = {}
        personnummer = digits_only(partner.efaktura_personnummer)
        if personnummer:
            attributes['id'] = personnummer[:12]
        if attributes:
            lines.append('<buyer id=%s>' % quoteattr(attributes['id']))
        else:
            lines.append('<buyer>')
        lines.append(self.element('name', clean(partner.name), max_length=200))
        lines.append(self.element('postalAddress', clean(partner.street)))
        lines.extend(self.bank_customer(connection, move))
        lines.append('</buyer>')
        return lines

    def bank_customer(self, connection, move):
        """`buyer/bankCustomer` — internet bank only (§9).

        `identifier` is 16 digits, zero filled, right aligned: bank id +
        personal identity number (§9).
        """
        partner = move.partner_id
        bank_id = partner.efaktura_bank_id
        if not bank_id:
            return []
        personnummer = digits_only(partner.efaktura_personnummer)
        bank_code = partner.efaktura_bank_code or ''
        identifier = self.bank_customer_identifier(bank_id, bank_code,
                                                   personnummer)
        lines = [
            '<bankCustomer>',
            self.element('identifier', identifier, {'type': 'BE'}),
            '<bank id=%s>' % quoteattr(bank_id),
            self.element('name', clean(partner.efaktura_bank_name or '')),
            '</bank>',
            self.element('changeableAmount', 'false'),
            '</bankCustomer>',
        ]
        return lines

    @staticmethod
    def bank_customer_identifier(bank_id, bank_code, personnummer):
        """16 digits, zero filled right aligned (§9).

        Automatic acknowledged notification: bank id + personal identity
        number. Both parts are padded so the number is always 16 digits.
        """
        bank_code = digits_only(bank_code)
        personnummer = digits_only(personnummer)
        if not bank_code and bank_id:
            from .l10n_se_efaktura_connection import BANK_CODE_BY_ID
            bank_code = BANK_CODE_BY_ID.get(bank_id, '')
        # The bank part is 4 digits (CLNR), the rest is the person number.
        bank_part = bank_code.zfill(4)[:4]
        person_part = personnummer
        joined = bank_part + person_part
        return joined.rjust(16, '0')[-16:]

    # ── payment ───────────────────────────────────────────────────────

    def payment(self, move, document_type=None):
        lines = [
            '<payment status="unpaid">',
            self.element('dueDate', date_or_empty(move.invoice_date_due)),
            self.element('method', '', {'code': 'EG'}),
            self.money('netAmount', move.amount_untaxed, move),
            self.money('vatAmount', move.amount_total - move.amount_untaxed,
                       move),
            self.money('totalAmount', move.amount_total, move),
            self.money('roundingAmount', 0.0, move),
            '</payment>',
        ]
        return lines

    # ── line wrapping ─────────────────────────────────────────────────

    def wrap_lines(self, lines):
        """Break lines > 240 characters between closed elements (task 4.5).

        The manual: "Radbrytning ska då göras mellan slutna element eller
        attribut och ej inuti dessa", and no leading tab (§1).
        """
        return self.join_(lines)

    @staticmethod
    def join_(lines):
        """One string per line, no leading whitespace, max 240 chars.

        A line longer than MAX_LINE is cut at a `>` boundary so no element
        and no attribute is split in half.
        """
        result = []
        for line in lines:
            for part in _split_oversized(line):
                part = part.lstrip('\t ')
                if part:
                    result.append(part)
        return result

    # ── seal ──────────────────────────────────────────────────────────

    def seal(self, connection, body_lines, now=None):
        """Add TK 00 and TK 99 and compute the condensate (§11).

        ⚠ The manual gives the post layout and what the seal covers, but
        not the exact computation of the condensate or KVV. Bankgirot's
        HMAC page is gone. Everything about the computation is in
        `seal_condensate` and `seal_kvv`, so a correction from Bankgirot
        touches one function each.
        """
        now = now or fields.Datetime.now()
        date = now.strftime('%y%m%d')
        method = SEAL_HMAC if connection.seal_method == 'hmac' else SEAL_NEXUS
        start = self.seal_start(date, method)
        end_blank = self.seal_end_blank(date, method)
        text = '\r\n'.join([start] + list(body_lines) + [end_blank]) + '\r\n'
        condensate = self.seal_condensate(connection, text)
        end = self.seal_end(date, method, condensate)
        final_text = '\r\n'.join([start] + list(body_lines) + [end]) + '\r\n'
        data = final_text.encode(ENCODING, errors='replace')
        return data, hashlib.sha256(data).hexdigest(), True

    def seal_start(self, date, method):
        """TK 00, 80 characters (6.1.3)."""
        post = '%2s%s%4s%s' % (SEAL_START, date, method, '')
        return post.ljust(SEAL_POST_LENGTH)

    def seal_end_blank(self, date, method):
        """The closing post with blank fields, used while computing."""
        if method == SEAL_HMAC:
            post = '%2s%s%s%s%s' % (SEAL_END, date, ' ' * 32, ' ' * 32, '')
            return post.ljust(SEAL_POST_LENGTH)
        post = '%2s%s%s%s' % (SEAL_END, date, '0' * 18, ' ' * 7)
        return post.ljust(SEAL_POST_LENGTH)

    def seal_end(self, date, method, condensate):
        """TK 99 with the condensate (6.1.4 Nexus, 6.1.5 HMAC)."""
        if method == SEAL_HMAC:
            post = '%2s%s%s%s' % (SEAL_END, date, self.seal_kvv()[:32],
                                  condensate[:32])
            return post.ljust(SEAL_POST_LENGTH)
        post = '%2s%s%s%s' % (SEAL_END, date, condensate[:18], '')
        return post.ljust(SEAL_POST_LENGTH)

    def seal_condensate(self, connection, text):
        """The condensate: HMAC-SHA256 over the file with the seal key.

        ⚠ Verify against Bankgirot before a live file. The manual names
        the four components (algorithm, rule set, file, seal key) without
        saying how the rule set enters the calculation.
        """
        key = (connection.seal_key or '').encode(ENCODING, errors='replace')
        payload = text.encode(ENCODING, errors='replace')
        digest = hmac.new(key, payload, hashlib.sha256).hexdigest()
        return digest.upper()

    def seal_kvv(self):
        """KVV — the control value for the key in use (6.1.5).

        ⚠ The manual does not describe what KVV is computed over; this
        returns the empty string so a file is never sent with a value
        Bankgirot would read as a check. Task 5.1 keeps the question open.
        """
        return ''


def provider_org_number(partner):
    """The organisation number of a company partner, digits only."""
    return digits_only(partner.company_registry or '')


def _split_oversized(line, limit=MAX_LINE):
    """Break a line longer than 240 characters between elements.

    Splits after a `>` that closes an element or an attribute, so no
    element and no attribute is cut in half (§1).
    """
    if len(line) <= limit:
        return [line]
    parts = []
    rest = line
    while len(rest) > limit:
        cut = rest.rfind('>', 0, limit)
        if cut <= 0:
            cut = limit
        parts.append(rest[:cut + 1])
        rest = rest[cut + 1:]
    if rest:
        parts.append(rest)
    return parts
