# -*- coding: utf-8 -*-
# Copyright (C) 2026 Vertel Sverige AB
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

import base64
import hashlib
from datetime import date

from odoo import fields, models, _
from odoo.exceptions import UserError

from ..models.l10n_se_rotrut_validate import (
    validate_request, buyer_identifier, executor_identifier, normalise)
from ..models.l10n_se_rotrut_xml import build_begaran


class L10nSeRotrutRequestWizard(models.TransientModel):
    _name = 'l10n_se.rotrut.request.wizard'
    _description = 'Create a payout request'

    name = fields.Char(
        required=True, default=lambda self: _('ROT/RUT request'),
        help="NamnPaBegaran (max 16 characters).")
    request_type = fields.Selection(
        [('ROT', 'ROT'), ('RUT', 'RUT'), ('GRON_TEKNIK', 'Green technology')],
        string='Request type', required=True, readonly=True)
    move_ids = fields.Many2many('account.move', string='Invoices')
    line_count = fields.Integer(compute='_compute_line_count')

    def _compute_line_count(self):
        for wiz in self:
            wiz.line_count = len(wiz.move_ids)

    def action_create_request(self):
        self.ensure_one()
        moves = self.move_ids
        validate_request(moves)

        typ = moves.rotrut_work_lines.mapped('rotrut_code_id.request_type')[0]
        utforare = normalise(executor_identifier(moves[0]))
        arenden = [self._arende(move) for move in moves]

        xml = build_begaran(
            namn=(self.name or _('ROT/RUT request'))[:16],
            typ=typ,
            utforare=utforare,
            arenden=arenden,
        )
        digest = hashlib.sha256(xml).hexdigest()
        filename = 'rotrut_%s_%s.xml' % (
            date.today().strftime('%Y%m%d'), typ.lower())
        request = self._create_request(moves, filename, xml, digest, typ)
        return {
            'type': 'ir.actions.act_window',
            'res_model': 'l10n_se.rotrut.request',
            'res_id': request.id,
            'view_mode': 'form',
            'target': 'current',
        }

    def _arende(self, move):
        """One Arende from one invoice."""
        buyer, _is_person = buyer_identifier(move.partner_id)
        arbeten = []
        for line in move.rotrut_work_lines:
            arbeten.append({
                'typ': line.rotrut_code_id.skv_code,
                'timmar': int(round(line.rotrut_hours or 0)) or None,
                'kostnad': int(round(line.price_total)),
            })
        material = move.invoice_line_ids.filtered(
            lambda l: l.is_material and not l.is_rotrut_deduction)
        if not arbeten:
            raise UserError(_(
                "%(move)s has no work line.", move=move.display_name))
        return {
            'faktura_nr': move.rotrut_invoice_ref or move.name,
            'kopare': normalise(buyer),
            'fastighet': {
                'beteckning': move.rotrut_property,
                'lagenhets_nr': move.rotrut_property_designation,
                'brf_orgnr': move.rotrut_brf_orgnr,
            },
            'arbeten': arbeten,
            'ovrig_kostnad': int(round(sum(material.mapped('price_total')))) or None,
            'betalningsdatum': move.rotrut_payment_date.isoformat()
                if move.rotrut_payment_date else None,
            'arbetskostnad': int(round(move.rotrut_workcost or 0.0)),
            'betalt_belopp': int(round(move.rotrut_paid_amount or 0.0)),
            'begart_belopp': int(round(move.rotrut_requested_amount or 0.0)),
            'underentreprenor': move.rotrut_underentreprenor,
            'bemanningsforetag': move.rotrut_bemanningsforetag,
        }

    def _create_request(self, moves, filename, xml, digest, typ):
        attachment = self.env['ir.attachment'].create({
            'name': filename,
            'raw': xml,
            'mimetype': 'application/xml',
        })
        request = self.env['l10n_se.rotrut.request'].create({
            'name': self.name,
            'move_id': moves[0].id,
            'request_type': typ,
            'filename': filename,
            'attachment_id': attachment.id,
            'sha256': digest,
        })
        # The reference is written once and then kept: the decision file
        # matches on it, so it must not follow a later rename of the invoice.
        for move in moves:
            if not move.rotrut_invoice_ref:
                move.rotrut_invoice_ref = move.name
        moves.write({'rotrut_request_ids': [(4, request.id)]})
        return request
