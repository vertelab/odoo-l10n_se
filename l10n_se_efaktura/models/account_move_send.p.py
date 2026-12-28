# Copyright 2026 Vertel Sverige AB (https://vertel.se)
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl.html).
"""e-faktura as a sending method in Send & Print (design D3).

Same pattern as `account_peppol`, `l10n_se_kivra` and `l10n_se_billo`: the
send flow calls the hooks below and the wizard builds its checkboxes from
`invoice_sending_method`. There is no dialog of our own.

Design D3 consequence: the invoice is not sent in the wizard — it is
queued, and the cron builds the file. `_hook_if_success` puts it in the
queue with status `queued`.
"""

import logging

from odoo import _, api, fields, models
from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)

EFAKTURA_METHOD = 'efaktura'


class AccountMoveSend(models.AbstractModel):
    _inherit = 'account.move.send'

    # ── Applicability (task 6.3) ──────────────────────────────────────

    def _is_applicable_to_company(self, method, company):
        # EXTENDS 'account'
        if method == EFAKTURA_METHOD:
            return company._efaktura_has_connection()
        return super()._is_applicable_to_company(method, company)

    def _is_applicable_to_move(self, method, move, **move_data):
        # EXTENDS 'account'
        if method == EFAKTURA_METHOD:
            return all([
                self._is_applicable_to_company(method, move.company_id),
                move.move_type in ('out_invoice', 'out_refund'),
                move.state == 'posted',
                move.currency_id.name == 'SEK',
                not move.partner_id.is_company,
                move.partner_id._efaktura_has_address(),
                move.partner_id.efaktura_registry_status == 'ja',
                not self._efaktura_already_queued(move),
            ])
        return super()._is_applicable_to_move(method, move, **move_data)

    @api.model
    def _efaktura_already_queued(self, move):
        """Task 6.5: an invoice already in a file is never queued again."""
        return bool(move._efaktura_delivery())

    def _get_default_sending_method(self, move):
        # EXTENDS 'account'
        preferred = move.commercial_partner_id.with_company(
            move.company_id).invoice_sending_method
        if (preferred == EFAKTURA_METHOD
                and self._is_applicable_to_move(EFAKTURA_METHOD, move)):
            return EFAKTURA_METHOD
        return super()._get_default_sending_method(move)

    # ── Alerts: why an invoice cannot go as e-faktura (task 6.3) ──────

    def _get_alerts(self, moves, moves_data):
        # EXTENDS 'account'
        alerts = super()._get_alerts(moves, moves_data)
        efaktura_moves = moves.filtered(
            lambda m: EFAKTURA_METHOD in moves_data.get(m, {}).get(
                'sending_methods', []))
        if not efaktura_moves:
            return alerts
        reasons = {}
        for move in efaktura_moves:
            for reason, domain in self._efaktura_alert_reasons():
                if move.filtered_domain(domain):
                    reasons.setdefault(reason,
                                       self.env['account.move'])
                    reasons[reason] |= move
        for reason, blocked in reasons.items():
            alerts['efaktura_%s' % reason] = {
                'level': 'warning',
                'message': _(
                    "e-faktura cannot send %(count)s invoice(s): %(reason)s",
                    count=len(blocked),
                    reason=self._efaktura_alert_text(reason)),
            }
        return alerts

    @api.model
    def _efaktura_alert_reasons(self):
        """`(reason key, domain)` per reason an invoice is not applicable."""
        return [
            ('not_sek', [('currency_id.name', '!=', 'SEK')]),
            ('company_partner', [('partner_id.is_company', '=', True)]),
            ('not_invoice', [('move_type', 'not in',
                              ('out_invoice', 'out_refund'))]),
            ('no_address', [('partner_id.efaktura_bank_id', '=', False)]),
            ('no_ssn', [('partner_id.efaktura_personnummer', '=', False)]),
            ('registry_no', [('partner_id.efaktura_registry_status', '=',
                              'nej')]),
            ('registry_unknown', [('partner_id.efaktura_registry_status',
                                   'in', (False, 'okant'))]),
            ('already_sent', [('efaktura_delivery_state', '!=', False)]),
        ]

    @api.model
    def _efaktura_alert_text(self, reason):
        return {
            'not_sek': _("only invoices in SEK can be sent as e-faktura."),
            'company_partner': _("B2B e-faktura (e-faktura företag) is "
                                 "outside this change; B2C only."),
            'not_invoice': _("only outgoing invoices can be sent as "
                             "e-faktura."),
            'no_address': _("the recipient has no internet bank address "
                            "(bank and personal identity number)."),
            'no_ssn': _("the recipient has no personal identity number."),
            'registry_no': _("the address register says the recipient does "
                             "not accept e-faktura."),
            'registry_unknown': _("the address register has no answer "
                                  "(okänt) — it is never assumed to be yes."),
            'already_sent': _("the invoice already has an e-faktura "
                              "delivery."),
        }.get(reason, reason)

    # ── Success: queue the invoice (task 6.4) ─────────────────────────

    def _hook_if_success(self, moves_data):
        # EXTENDS 'account'
        result = super()._hook_if_success(moves_data)
        for move, move_data in moves_data.items():
            if EFAKTURA_METHOD not in move_data.get('sending_methods', []):
                continue
            connection = move.company_id._efaktura_connection()
            if not connection:
                continue
            move._efaktura_queue(connection)
        return result

    # ── Errors (no silent fallback to email, task 6.6) ────────────────

    def _hook_if_errors(self, moves_data, allow_raising=True):
        # EXTENDS 'account'
        for move, move_data in moves_data.items():
            if EFAKTURA_METHOD in move_data.get('sending_methods', []) \
                    and move_data.get('error'):
                move.message_post(body=_(
                    "e-faktura: %s", move_data['error']))
        return super()._hook_if_errors(
            moves_data, allow_raising=allow_raising)
