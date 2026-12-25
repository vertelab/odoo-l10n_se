# -*- coding: utf-8 -*-
# Copyright 2026 Vertel Sverige AB (https://vertel.se)
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl.html).
"""The Kivra transport — the `edi.transport.type` behind the Kivra channel.

The envelope payload *is* the Kivra content JSON that `l10n_se_kivra`
already built and stored on the delivery: `pack` hands those exact bytes to
the envelope and `send` posts them. A retry therefore sends the same bytes
(Kivra's duplicate control is payload based).

The envelope owns the queue state and the event log; `l10n_se_kivra.delivery`
stays the Kivra channel record (its own view, the webhook match).
"""

import base64
import json
import logging

from odoo import _, models
from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)


class EdiTransportTypeKivra(models.AbstractModel):
    _name = 'edi.transport.type.kivra'
    _inherit = 'edi.transport.type'
    _description = 'EDI Transport Type: Kivra'

    # ── resolve ────────────────────────────────────────────────────────

    def resolve(self, transport, partner, message_types=None):
        connection = self._connection(partner.company_id or
                                      self.env.company)
        if not connection:
            return {}
        return {
            'channel': 'kivra',
            'recipient_key': partner.email or False,
            'reachable': bool(partner._kivra_identifier()),
            'detail': 'Kivra connection %s' % connection.name,
        }

    def _connection(self, company):
        return self.env['l10n_se_kivra.connection'].search([
            ('company_id', '=', (company or self.env.company).id),
            ('active', '=', True)], limit=1)

    # ── pack ───────────────────────────────────────────────────────────

    def _source(self, message):
        if message.res_model and message.res_id:
            return self.env[message.res_model].browse(message.res_id).exists()
        return False

    def pack(self, transport, messages):
        """The envelope payload is the stored Kivra content JSON."""
        message = messages[:1]
        source = self._source(message)
        delivery = source.kivra_delivery_ids[:1] if source else False
        if not delivery or not delivery.payload_json:
            raise UserError(_(
                "No Kivra payload to pack for %s.",
                source.display_name if source else (message.name or '')))
        return {
            'payload': delivery.payload_json.encode('utf-8'),
            'filename': '%s-kivra.json' % (
                source.name or message.name or 'content'),
            'mimetype': 'application/json',
        }

    # ── send ───────────────────────────────────────────────────────────

    def send(self, transport, envelope):
        """Post the envelope payload to Kivra and record the result."""
        payload_json = self._payload_json(envelope)
        payload = json.loads(payload_json)
        message = envelope.message_ids[:1]
        source = self._source(message)
        delivery = source.kivra_delivery_ids[:1] if source else False
        connection = (delivery.connection_id if delivery
                      else self._connection(envelope.sender.company_id
                                            if envelope.sender else None))
        if not connection:
            raise UserError(_("No active Kivra connection."))
        client = self.env['l10n_se_kivra.client']
        try:
            content_key, response = client.post_content(connection, payload)
        except Exception as error:  # noqa: BLE001 - recorded on the delivery
            self._mark_delivery_error(delivery, error)
            raise self._delivery_error(error)
        if delivery:
            delivery.write({
                'state': 'sent',
                'content_key': content_key,
                'http_status': response.status_code,
                'sent_at': self.env.cr.now(),
            })
        return {'provider_ref': content_key}

    def _payload_json(self, envelope):
        """The envelope payload: base64 in the Binary field, JSON inside."""
        payload = envelope.payload or b''
        if isinstance(payload, bytes):
            raw = payload
        else:
            raw = payload.encode('utf-8')
        try:
            return base64.b64decode(raw).decode('utf-8')
        except Exception:  # noqa: BLE001 - not base64: the JSON itself
            return raw.decode('utf-8')

    def _mark_delivery_error(self, delivery, error):
        if not delivery:
            return
        delivery.write({
            'state': 'error',
            'error_code': getattr(error, 'kivra_code', False),
            'error_message': str(error),
            'correlation_id': getattr(error, 'correlation_id', False),
            'http_status': getattr(error, 'http_status', False),
        })

    def _delivery_error(self, error):
        """Translate a Kivra error to the queue's error contract.

        4xx is a problem with the request (stop the envelope at once), 5xx is
        safe to retry (`edi_delivery_error.classify_error`).
        """
        from odoo.addons.edi_base.models.edi_delivery_error import (
            EdiDeliveryError)
        return EdiDeliveryError(
            str(error), status=getattr(error, 'http_status', None),
            code=getattr(error, 'kivra_code', None))

    # ── receipts ───────────────────────────────────────────────────────

    def parse_receipt(self, transport, raw):
        """A Kivra payment webhook is a receipt — map it to the contract."""
        data = raw or {}
        return {
            'kind': 'recipient_acknowledged'
            if data.get('payment_event') == 'settled' else 'unknown',
            'external_ref': data.get('content_key'),
            'correlation_key': data.get('remittance_string'),
        }
