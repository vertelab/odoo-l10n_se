# -*- coding: utf-8 -*-
# Copyright 2026 Vertel Sverige AB (https://vertel.se)
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl.html).
"""The public webhook receiver.

One route per connection, chosen by a random slug. Mynt is told the full URL
and the token header at integration time; we use `partner-api-token` — the
same name as the API's own header.

The route stores the payload and answers 200 straight away. No booking, no
receipt handling, nothing heavy in the request (spec).
"""
import json
import logging

from odoo import http
from odoo.http import request

_logger = logging.getLogger(__name__)

TOKEN_HEADER = 'partner-api-token'

# What Mynt expects back: 200, 201 or 204.
OK = 200


class L10nSeMyntApiWebhook(http.Controller):

    @http.route(
        '/l10n_se_mynt_api/webhook/<string:slug>',
        auth='none', methods=['POST'], csrf=False, type='http',
        save_session=False)
    def mynt_webhook(self, slug, **kwargs):
        raw = request.httprequest.get_data(as_text=True) or ''
        connection_model = request.env['l10n_se_mynt_api.connection']
        token = request.httprequest.headers.get(TOKEN_HEADER) or ''
        connection, status = connection_model._mynt_webhook_accept(slug, token)
        if status == 404:
            _logger.info("Mynt webhook: unknown slug %s", slug)
            return request.make_response('unknown connection', status=404)
        if status == 403:
            _logger.warning(
                "Mynt webhook: wrong token for connection %s", connection.id)
            return request.make_response('forbidden', status=403)
        try:
            payload = json.loads(raw) if raw else {}
        except ValueError:
            payload = {}
        event_type, event_key = connection._mynt_event_key(payload, raw)
        if event_key:
            request.env['l10n_se_mynt_api.event'].sudo()._mynt_store(
                connection, event_key, raw or json.dumps(payload), event_type)
        else:
            _logger.info(
                "Mynt webhook: payload without an event key on connection %s; "
                "stored under a hash", connection.id)
            request.env['l10n_se_mynt_api.event'].sudo()._mynt_store(
                connection, 'raw:%s' % abs(hash(raw)), raw or '{}', 'unknown')
        # Committed so the answer does not depend on the cron.
        request.env.cr.commit()
        return request.make_response('', status=OK)
