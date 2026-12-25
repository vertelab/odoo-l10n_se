# -*- coding: utf-8 -*-
# Copyright 2026 Vertel Sverige AB (https://vertel.se)
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl.html).
"""The bridge (design D14/D15 of message-delivery-queue).

`l10n_se_kivra` has one seam: `_kivra_transmit(...)` posts the stored
payload directly. This module overrides it and puts the shipment in the
`edi.envelope` queue instead — one envelope per invoice, sent by
`cron.task`, with the stored payload as the envelope payload.

Installed automatically when both `l10n_se_kivra` and `edi_base` are
installed. Without `edi_base` the Kivra module posts directly, as before.
"""

import base64
import logging

from odoo import _, models
from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)

KIVRA_CHANNEL_CODE = 'kivra'


class AccountMoveSend(models.AbstractModel):
    _inherit = 'account.move.send'

    def _kivra_transmit(self, invoice, delivery, connection, payload,
                        payload_json):
        """Queue the Kivra shipment in `edi.envelope` instead of posting."""
        envelope = invoice._kivra_queue_envelope(delivery)
        if not envelope:
            # No channel/transport for Kivra (never a silent fallback) —
            # post directly, as the Kivra module does on its own.
            return super()._kivra_transmit(
                invoice, delivery, connection, payload, payload_json)
        return delivery


class AccountMove(models.Model):
    _inherit = 'account.move'

    def _kivra_queue_envelope(self, delivery):
        """One queued envelope for the invoice on the Kivra channel (D15).

        Returns the envelope, or an empty recordset when the channel is not
        configured (no transport for `kivra`) so the caller posts directly.
        """
        self.ensure_one()
        channel = self.env['edi.channel'].search(
            [('code', '=', KIVRA_CHANNEL_CODE)], limit=1)
        if not channel:
            return self.env['edi.envelope']
        transport = self.env['edi.transport'].search(
            [('channel_id', '=', channel.id),
             ('transport_type', '=', KIVRA_CHANNEL_CODE)], limit=1)
        if not transport:
            return self.env['edi.envelope']
        envelope = self.env['edi.envelope'].search([
            ('res_model', '=', self._name), ('res_id', '=', self.id),
            ('channel_id', '=', channel.id),
            ('queue_state', 'in', ('queued', 'retry', 'packed', 'sending')),
        ], order='id desc', limit=1)
        if envelope:
            return envelope
        envelope = self.env['edi.envelope'].create({
            'name': self.name,
            'res_model': self._name,
            'res_id': self.id,
            'receiver': self.partner_id.id,
            'sender': self.company_id.partner_id.id,
            'channel_id': channel.id,
            'transport_id': transport.id,
            'message_type': 'invoice',
            'payload': base64.b64encode(
                delivery.payload_json.encode('utf-8')),
            'payload_filename': '%s-kivra.json' % (self.name or 'content'),
            'mimetype': 'application/json',
            'payload_hash': delivery.payload_hash,
        })
        self.env['edi.message'].create({
            'name': self.name,
            'message_type': 'invoice',
            'receiver': self.partner_id.id,
            'sender': self.company_id.partner_id.id,
            'res_model': self._name,
            'res_id': self.id,
            'envelope_id': envelope.id,
        })
        return envelope
