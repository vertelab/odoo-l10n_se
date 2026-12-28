# -*- coding: utf-8 -*-
# Copyright (C) 2026 Vertel Sverige AB
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).
"""Import Skatteverket's decision file (JSON, schema V1)."""

import base64
import json

from odoo import fields, models, _
from odoo.exceptions import UserError


def parse_beslut(data):
    """Parse and validate the decision file.

    :returns dict with ``utforare`` and a flat list of arenden, each with
        ``referensnummer``, ``personnummer``, ``fakturanummer`` and
        ``godkantBelopp``.
    """
    if isinstance(data, bytes):
        data = data.decode('utf-8')
    try:
        payload = json.loads(data)
    except ValueError as exc:
        raise UserError(_("The decision file is not valid JSON: %s", exc)) from exc

    if not isinstance(payload, dict):
        raise UserError(_("The decision file must contain a JSON object."))
    for key in ('version', 'utforare', 'beslut'):
        if key not in payload:
            raise UserError(_(
                "The decision file is missing the required field '%s'.", key))
    if not isinstance(payload['beslut'], list):
        raise UserError(_("'beslut' must be a list in the decision file."))

    rows = []
    for beslut in payload['beslut']:
        if not isinstance(beslut, dict):
            raise UserError(_("Each beslut must be an object."))
        for key in ('namn', 'referensnummer', 'arenden'):
            if key not in beslut:
                raise UserError(_(
                    "A beslut in the decision file is missing '%s'.", key))
        referens = beslut['referensnummer']
        for arende in beslut['arenden']:
            for key in ('personnummer', 'fakturanummer', 'godkantBelopp'):
                if key not in arende:
                    raise UserError(_(
                        "An arende in the decision file is missing '%s'.", key))
            rows.append({
                'referensnummer': referens,
                'personnummer': arende['personnummer'],
                'fakturanummer': arende['fakturanummer'],
                'godkantBelopp': int(arende['godkantBelopp']),
            })
    return {'version': payload['version'], 'utforare': payload['utforare'],
            'rows': rows}


class L10nSeRotrutBeslutImport(models.TransientModel):
    _name = 'l10n_se.rotrut.beslut.import'
    _description = 'Import a decision file from Skatteverket'

    data_file = fields.Binary(string='Decision file', required=True)
    filename = fields.Char()
    preview = fields.Html(compute='_compute_preview', sanitize=False)
    matched = fields.Many2many('account.move', compute='_compute_preview')

    def _parse(self):
        self.ensure_one()
        return parse_beslut(base64.b64decode(self.data_file or b''))

    def _find_moves(self, rows):
        """Match on rotrut_invoice_ref first, then on move.name."""
        moves = self.env['account.move']
        for row in rows:
            number = str(row['fakturanummer'])
            move = self.env['account.move'].search([
                ('rotrut_invoice_ref', '=', number),
            ], limit=1)
            if not move:
                move = self.env['account.move'].search([
                    ('name', '=', number),
                    ('move_type', 'in', ('out_invoice', 'out_refund')),
                ], limit=1)
            if move:
                moves |= move
        return moves

    def _compute_preview(self):
        for wiz in self:
            wiz.matched = False
            wiz.preview = False
            if not wiz.data_file:
                continue
            try:
                parsed = wiz._parse()
            except UserError as exc:
                wiz.preview = str(exc)
                continue
            found = wiz._find_moves(parsed['rows'])
            unknown = [r['fakturanummer'] for r in parsed['rows']
                       if not found.filtered(
                           lambda m, n=str(r['fakturanummer']):
                           (m.rotrut_invoice_ref or m.name) == n)]
            lines = ['<ul>']
            for row in parsed['rows']:
                move = wiz._find_moves([row])
                if move:
                    lines.append(
                        '<li>%s → %s (%s kr)</li>' % (
                            row['fakturanummer'], move.display_name,
                            row['godkantBelopp']))
                else:
                    lines.append(
                        '<li>Unknown invoice: %s (%s kr)</li>' % (
                            row['fakturanummer'], row['godkantBelopp']))
            lines.append('</ul>')
            wiz.matched = found
            wiz.preview = '\n'.join(lines)

    def action_import(self):
        self.ensure_one()
        parsed = self._parse()
        rows = parsed['rows']
        applied = 0
        unknown = []
        for row in rows:
            move = self._find_moves([row])
            if not move:
                unknown.append(str(row['fakturanummer']))
                continue
            move.write({
                'rotrut_approved_amount': row['godkantBelopp'],
                'rotrut_decision_reference': row['referensnummer'],
            })
            applied += 1
        message = _(
            "Imported %(applied)s decisions. Unknown invoices: %(unknown)s",
            applied=applied, unknown=', '.join(unknown) or _('none'))
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'title': _('Decision file'),
                'message': message,
                'sticky': True,
            },
        }
