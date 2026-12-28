# -*- coding: utf-8 -*-
# Copyright 2026 Vertel Sverige AB (https://vertel.se)
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl.html).
import logging

from odoo import api, fields, models

_logger = logging.getLogger(__name__)


class L10nSeMyntApiEvent(models.Model):
    """One raw webhook payload, stored before anything is processed.

    The route only stores and answers 200; the cron does the work. The
    unique key (connection, event_key) is what makes Mynt's retries for up
    to four days harmless.
    """
    _name = 'l10n_se_mynt_api.event'
    _description = 'Mynt Webhook Event'
    _order = 'id desc'

    connection_id = fields.Many2one(
        'l10n_se_mynt_api.connection', string="Connection", required=True,
        index=True, ondelete='cascade')
    event_key = fields.Char(
        string="Event Key", required=True, index=True,
        help="transaction:{id}:{rev} for transactions, the document id for "
             "document events, card_assignment:{companyId}:{timestamp} for "
             "the onboarding picks.")
    payload_json = fields.Text(string="Payload", required=True)
    event_type = fields.Selection([
        ('transaction', 'Transaction'),
        ('document', 'Document'),
        ('card_assignment', 'Card Assignment'),
        ('unknown', 'Unknown'),
    ], string="Event Type", default='unknown', index=True)
    received_at = fields.Datetime(
        string="Received At", default=fields.Datetime.now, required=True)
    processed_at = fields.Datetime(string="Processed At", copy=False)
    state = fields.Selection([
        ('pending', 'Pending'),
        ('done', 'Done'),
        ('error', 'Error'),
    ], string="State", default='pending', index=True)
    error = fields.Text(string="Error", copy=False)

    _sql_constraints = [
        ('connection_event_key_uniq',
         'UNIQUE(connection_id, event_key)',
         'The event is stored once per connection.'),
    ]

    @api.model
    def _mynt_store(self, connection, event_key, payload, event_type):
        """Store the payload unless it is already there; return the event."""
        event = self.search([
            ('connection_id', '=', connection.id),
            ('event_key', '=', event_key),
        ], limit=1)
        if event:
            return event
        return self.create({
            'connection_id': connection.id,
            'event_key': event_key,
            'payload_json': payload,
            'event_type': event_type,
        })

    def _mynt_lock_pending(self, limit=50):
        """Lock pending events so two cron runs never take the same one."""
        self.env.cr.execute("""
            SELECT id FROM l10n_se_mynt_api_event
             WHERE state = 'pending'
          ORDER BY id
             LIMIT %s
               FOR UPDATE SKIP LOCKED
        """, (limit,))
        return self.browse([row[0] for row in self.env.cr.fetchall()])
