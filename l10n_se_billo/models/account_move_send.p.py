# Copyright 2026 Vertel Sverige AB (https://vertel.se)
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl.html).
"""Billo as a sending method in Send & Print (design D3).

Same pattern as `account_peppol` and `l10n_se_kivra`: the send flow calls
the hooks below, and the wizard builds its checkboxes from the
`invoice_sending_method` selection. No dialog of our own, no separate
button — an invoice is sent with the same wizard whether the channel is
email, Peppol or Billo.
"""

import json
import logging

from odoo import _, api, fields, models
from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)

BILLO_METHOD = 'billo'


class AccountMoveSend(models.AbstractModel):
    _inherit = 'account.move.send'

    # ── Applicability ──────────────────────────────────────────────────

    def _is_applicable_to_company(self, method, company):
        # EXTENDS 'account'
        if method == BILLO_METHOD:
            return company._billo_has_connection()
        return super()._is_applicable_to_company(method, company)

    def _is_applicable_to_move(self, method, move, **move_data):
        # EXTENDS 'account'
        if method == BILLO_METHOD:
            return all([
                self._is_applicable_to_company(method, move.company_id),
                move.move_type == 'out_invoice',
                move.state == 'posted',
                move.currency_id.name == 'SEK',
                not move.partner_id.is_company,
                bool(move.partner_id._billo_identifier()),
                not move._billo_sent_delivery(),
            ])
        return super()._is_applicable_to_move(method, move, **move_data)

    def _get_default_sending_method(self, move):
        # EXTENDS 'account'
        preferred = move.commercial_partner_id.with_company(
            move.company_id).invoice_sending_method
        if (preferred == BILLO_METHOD
                and self._is_applicable_to_move(BILLO_METHOD, move)):
            return BILLO_METHOD
        return super()._get_default_sending_method(move)

    # ── Alerts (why an invoice cannot go by Billo) ─────────────────────

    def _get_alerts(self, moves, moves_data):
        # EXTENDS 'account'
        alerts = super()._get_alerts(moves, moves_data)
        billo_moves = moves.filtered(
            lambda m: BILLO_METHOD in moves_data.get(m, {}).get(
                'sending_methods', []))
        if not billo_moves:
            return alerts
        reasons = {}
        for move in billo_moves:
            for reason, query in self._billo_alert_reasons():
                if move.filtered_domain(query):
                    reasons.setdefault(reason, self.env['account.move'])
                    reasons[reason] |= move
        for reason, blocked in reasons.items():
            key = 'billo_%s' % reason
            alerts[key] = {
                'level': 'warning',
                'message': _(
                    "Billo cannot send %(count)s invoice(s): %(reason)s",
                    count=len(blocked),
                    reason=self._billo_alert_text(reason)),
            }
        return alerts

    @api.model
    def _billo_alert_reasons(self):
        """`(reason key, domain)` per reason an invoice is not applicable."""
        return [
            ('not_sek', [('currency_id.name', '!=', 'SEK')]),
            ('company_partner', [('partner_id.is_company', '=', True)]),
            ('not_invoice', [('move_type', '!=', 'out_invoice')]),
            ('already_sent', [('billo_delivery_state', '=', 'sent')]),
        ]

    @api.model
    def _billo_alert_text(self, reason):
        return {
            'not_sek': _("only invoices in SEK can be sent through Billo."),
            'company_partner': _("only private persons can receive Billo "
                                 "content in this module."),
            'not_invoice': _("only outgoing invoices are supported."),
            'already_sent': _("the invoice already has a sent Billo "
                              "delivery."),
        }.get(reason, reason)

    # ── The send (after the PDF is rendered) ───────────────────────────

    def _call_web_service_after_invoice_pdf_render(self, invoices_data):
        # EXTENDS 'account'
        super()._call_web_service_after_invoice_pdf_render(invoices_data)
        billo_invoices = {
            invoice: invoice_data
            for invoice, invoice_data in invoices_data.items()
            if BILLO_METHOD in invoice_data.get('sending_methods', [])
        }
        if not billo_invoices:
            return
        for invoice, invoice_data in billo_invoices.items():
            try:
                self._billo_send_invoice(invoice, invoice_data)
            except Exception as error:  # noqa: BLE001 - reported on the move
                _logger.info("Billo: %s failed: %s", invoice.name, error)
                invoice_data['error'] = str(error)
                invoice_data['error_but_continue'] = True

    def _billo_send_invoice(self, invoice, invoice_data):
        """Build the payload, store it and hand it to the transport."""
        connection = invoice.company_id._billo_connection()
        if not connection:
            raise UserError(_("No active Billo connection."))
        if invoice._billo_sent_delivery():
            # Already delivered — nothing to do (task 5.4).
            return invoice._billo_sent_delivery()
        payload_builder = self.env['l10n_se_billo.payload']
        recipient = invoice.partner_id._billo_match(connection)
        if not recipient:
            raise UserError(_(
                "The recipient of %s is not in Billo.", invoice.name))
        self.env['l10n_se_billo.delivery']._check_rate_limit(
            invoice.partner_id)
        pdf_values = invoice_data.get('pdf_attachment_values') or {}
        payload = invoice._billo_invoice_payload(
            connection, recipient, pdf_values, payload_builder)
        payload_json = json.dumps(payload)
        payload_hash = self.env['l10n_se_billo.delivery'].make_hash(
            payload_json)

        delivery = self.env['l10n_se_billo.delivery'].create({
            'move_id': invoice.id,
            'connection_id': connection.id,
            'message_type': 'invoice',
            'payload_json': payload_json,
            'payload_hash': payload_hash,
            'state': 'sending',
            'attempt_count': 1,
        })
        return self._billo_transmit(invoice, delivery, connection, payload)

    def _billo_transmit(self, invoice, delivery, connection, payload):
        """Send the stored payload now.

        This is the seam: the bridge module ``l10n_se_billo_edi`` overrides
        it and puts the shipment in the ``edi.envelope`` queue instead of
        posting synchronously.
        """
        client = self.env['l10n_se_billo.client']
        try:
            object_key, response = client.post_content(connection, payload)
        except Exception as error:
            delivery.write({
                'state': 'error',
                'error_code': getattr(error, 'billo_code', False),
                'error_message': str(error),
                'http_status': getattr(error, 'http_status', False),
            })
            raise
        delivery.write({
            'state': 'sent',
            'object_key': object_key,
            'http_status': response.status_code,
            'sent_at': fields.Datetime.now(),
        })
        invoice.message_post(body=_(
            "Sent to Billo (object key %s).", object_key or '-'))
        return delivery

    # ── Errors ─────────────────────────────────────────────────────────

    def _hook_if_errors(self, moves_data, allow_raising=True):
        # EXTENDS 'account'
        for move, move_data in moves_data.items():
            if BILLO_METHOD in move_data.get('sending_methods', []) \
                    and move_data.get('error'):
                move.message_post(body=_(
                    "Billo: %s", move_data['error']))
        return super()._hook_if_errors(
            moves_data, allow_raising=allow_raising)
