# -*- coding: utf-8 -*-
# Copyright 2026 Vertel Sverige AB (https://vertel.se)
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl.html).
"""Kivra as a sending method in Send & Print (design D3).

Same pattern as `account_peppol`: the send flow calls the hooks below, and
the wizard builds its checkboxes from the `invoice_sending_method`
selection. No dialog of our own, no separate button — an invoice is sent
with the same wizard whether the channel is email, Peppol or Kivra.
"""

import base64
import json
import logging

from odoo import _, api, fields, models
from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)

KIVRA_METHOD = 'kivra'


class AccountMoveSend(models.AbstractModel):
    _inherit = 'account.move.send'

    # ── Applicability ──────────────────────────────────────────────────

    def _is_applicable_to_company(self, method, company):
        # EXTENDS 'account'
        if method == KIVRA_METHOD:
            return company._kivra_has_connection()
        return super()._is_applicable_to_company(method, company)

    def _is_applicable_to_move(self, method, move, **move_data):
        # EXTENDS 'account'
        if method == KIVRA_METHOD:
            return all([
                self._is_applicable_to_company(method, move.company_id),
                move.move_type == 'out_invoice',
                move.state == 'posted',
                move.currency_id.name == 'SEK',
                not move.partner_id.is_company,
                bool(move.partner_id._kivra_identifier()),
                not move._kivra_sent_delivery(),
            ])
        return super()._is_applicable_to_move(method, move, **move_data)

    def _get_default_sending_method(self, move):
        # EXTENDS 'account'
        preferred = move.commercial_partner_id.with_company(
            move.company_id).invoice_sending_method
        if (preferred == KIVRA_METHOD
                and self._is_applicable_to_move(KIVRA_METHOD, move)):
            return KIVRA_METHOD
        return super()._get_default_sending_method(move)

    # ── Alerts (why an invoice cannot go by Kivra) ─────────────────────

    def _get_alerts(self, moves, moves_data):
        # EXTENDS 'account'
        alerts = super()._get_alerts(moves, moves_data)
        kivra_moves = moves.filtered(
            lambda m: KIVRA_METHOD in moves_data.get(m, {}).get(
                'sending_methods', []))
        if not kivra_moves:
            return alerts
        reasons = {}
        for move in kivra_moves:
            for reason, query in self._kivra_alert_reasons():
                if move.filtered_domain(query):
                    reasons.setdefault(reason, self.env['account.move'])
                    reasons[reason] |= move
        for reason, blocked in reasons.items():
            key = 'kivra_%s' % reason
            alerts[key] = {
                'level': 'warning',
                'message': _(
                    "Kivra cannot send %(count)s invoice(s): %(reason)s",
                    count=len(blocked),
                    reason=self._kivra_alert_text(reason)),
            }
        return alerts

    @api.model
    def _kivra_alert_reasons(self):
        """`(reason key, domain)` per reason an invoice is not applicable."""
        return [
            ('not_sek', [('currency_id.name', '!=', 'SEK')]),
            ('company_partner', [('partner_id.is_company', '=', True)]),
            ('not_invoice', [('move_type', '!=', 'out_invoice')]),
            ('already_sent', [('kivra_delivery_state', '=', 'sent')]),
        ]

    @api.model
    def _kivra_alert_text(self, reason):
        return {
            'not_sek': _("only invoices in SEK can be sent through Kivra."),
            'company_partner': _("only private persons can receive Kivra "
                                 "content in this module."),
            'not_invoice': _("only outgoing invoices are supported."),
            'already_sent': _("the invoice already has a sent Kivra "
                              "delivery."),
        }.get(reason, reason)

    # ── The send (after the PDF is rendered) ───────────────────────────

    def _call_web_service_after_invoice_pdf_render(self, invoices_data):
        # EXTENDS 'account'
        super()._call_web_service_after_invoice_pdf_render(
            invoices_data)
        kivra_invoices = {
            invoice: invoice_data
            for invoice, invoice_data in invoices_data.items()
            if KIVRA_METHOD in invoice_data.get('sending_methods', [])
        }
        if not kivra_invoices:
            return
        for invoice, invoice_data in kivra_invoices.items():
            try:
                self._kivra_send_invoice(invoice, invoice_data)
            except Exception as error:  # noqa: BLE001 - reported on the move
                _logger.info("Kivra: %s failed: %s", invoice.name, error)
                invoice_data['error'] = str(error)
                invoice_data['error_but_continue'] = True
                invoice.kivra_delivery_ids[:1]

    def _kivra_send_invoice(self, invoice, invoice_data):
        """Build the payload, store it and hand it to the transport."""
        connection = invoice.company_id._kivra_connection()
        if not connection:
            raise UserError(_("No active Kivra connection."))
        if invoice._kivra_sent_delivery():
            # Already delivered — nothing to do (task 4.5).
            return invoice._kivra_sent_delivery()
        payload_builder = self.env['l10n_se_kivra.payload']
        recipient = invoice.partner_id._kivra_match(connection)
        if not recipient:
            raise UserError(_(
                "The recipient of %s is not in Kivra.", invoice.name))
        pdf_values = invoice_data.get('pdf_attachment_values') or {}
        payload = invoice._kivra_invoice_payload(
            connection, recipient, pdf_values, payload_builder)
        payload_json = json.dumps(payload)
        payload_hash = self.env['l10n_se_kivra.delivery'].make_hash(
            payload_json)

        delivery = self.env['l10n_se_kivra.delivery'].create({
            'move_id': invoice.id,
            'connection_id': connection.id,
            'message_type': 'invoice',
            'payload_kind': 'invoice',
            'payload_json': payload_json,
            'payload_hash': payload_hash,
            'state': 'sending',
            'attempt_count': 1,
        })
        return self._kivra_transmit(invoice, delivery, connection, payload,
                                    payload_json)

    def _kivra_transmit(self, invoice, delivery, connection, payload,
                        payload_json):
        """Send the stored payload now.

        This is the seam: the bridge module ``l10n_se_kivra_edi`` overrides
        it and puts the shipment in the ``edi.envelope`` queue instead of
        posting synchronously.
        """
        client = self.env['l10n_se_kivra.client']
        try:
            content_key, response = client.post_content(connection, payload)
        except Exception as error:
            delivery.write({
                'state': 'error',
                'error_code': getattr(error, 'kivra_code', False),
                'error_message': str(error),
                'correlation_id': getattr(error, 'correlation_id', False),
                'http_status': getattr(error, 'http_status', False),
            })
            raise
        delivery.write({
            'state': 'sent',
            'content_key': content_key,
            'http_status': response.status_code,
            'sent_at': fields.Datetime.now(),
        })
        invoice.message_post(body=_(
            "Sent to Kivra (content key %s).", content_key or '-'))
        return delivery

    # ── Errors ─────────────────────────────────────────────────────────

    def _hook_if_errors(self, moves_data, allow_raising=True):
        # EXTENDS 'account'
        for move, move_data in moves_data.items():
            if KIVRA_METHOD in move_data.get('sending_methods', []) \
                    and move_data.get('error'):
                move.message_post(body=_(
                    "Kivra: %s", move_data['error']))
        return super()._hook_if_errors(
            moves_data, allow_raising=allow_raising)
