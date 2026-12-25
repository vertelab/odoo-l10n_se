# -*- coding: utf-8 -*-
# Copyright 2026 Vertel Sverige AB (https://vertel.se)
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl.html).
"""Kivra payment webhooks (design D8).

The route is public by design: the signature is the authentication. It
answers 200 at once (Kivra's deadline is one second) and leaves the
processing to the cron — a slow booking must never delay the answer.
"""

import base64
import hashlib
import hmac
import json
import logging
import time

from odoo import http
from odoo.http import request

_logger = logging.getLogger(__name__)

# Kivra retries up to ten times; a timestamp outside this window is refused.
TIMESTAMP_TOLERANCE = 5 * 60


def verify_signature(secret, webhook_id, timestamp, raw_body, signature):
    """Standard Webhooks: `id.timestamp.raw_body` signed with HMAC-SHA256.

    Returns True when any of the signatures (`v1,<b64>`) matches. The
    comparison is constant time.
    """
    if not secret or not signature:
        return False
    try:
        secret_bytes = base64.b64decode(secret)
    except (ValueError, TypeError):
        secret_bytes = (secret or '').encode('utf-8')
    signed = ('%s.%s.%s' % (webhook_id, timestamp, raw_body)).encode('utf-8')
    expected = base64.b64encode(
        hmac.new(secret_bytes, signed, hashlib.sha256).digest()).decode()
    for candidate in (signature or '').split():
        value = candidate.split(',', 1)[-1].strip()
        if hmac.compare_digest(value, expected):
            return True
    return False


class KivraWebhook(http.Controller):

    @http.route('/l10n_se_kivra/webhook/<int:connection_id>',
                type='http', auth='none', csrf=False,
                methods=['POST'], save_session=False)
    def kivra_webhook(self, connection_id, **kwargs):
        connection = request.env['l10n_se_kivra.connection'].sudo().browse(
            connection_id).exists()
        if not connection:
            return request.make_response('', status=404)
        raw_body = request.httprequest.get_data(cache=False) or b''
        webhook_id = request.httprequest.headers.get('webhook-id') or ''
        timestamp = request.httprequest.headers.get('webhook-timestamp') or ''
        signature = request.httprequest.headers.get('webhook-signature') or ''
        try:
            ts = int(timestamp)
        except (TypeError, ValueError):
            return request.make_response('bad timestamp', status=400)
        if abs(time.time() - ts) > TIMESTAMP_TOLERANCE:
            return request.make_response('stale timestamp', status=400)
        if not verify_signature(
                connection.webhook_secret, webhook_id, timestamp,
                raw_body.decode('utf-8', errors='replace'), signature):
            return request.make_response('bad signature', status=401)
        try:
            payload = json.loads(raw_body or b'{}')
        except ValueError:
            return request.make_response('bad payload', status=400)
        request.env['l10n_se_kivra.webhook.event'].sudo()._from_payload(
            connection, webhook_id, payload)
        # 200 within a second: the booking happens in the cron, not here.
        return request.make_response('ok', status=200)
