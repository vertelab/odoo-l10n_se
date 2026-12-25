# -*- coding: utf-8 -*-
# Copyright 2026 Vertel Sverige AB (https://vertel.se)
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl.html).
"""Kivra Tenant API client.

Every call goes through a connection (`l10n_se_kivra.connection`): the base
URL comes from its environment, the token is cached on the connection with
its expiry, and errors are parsed into `KivraError` with the codes and the
correlation id Kivra's support asks for.

The contract is in `docs/kivra-kontrakt.md`.
"""

import base64
import json
import logging
import time

from datetime import timedelta

from odoo import _, fields, models
from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)

try:
    import requests
except ImportError:  # pragma: no cover
    requests = None

# Kivra's content limit is the whole JSON object for one recipient, including
# embedded files. With a responsive_part it is 2 MB (docs/kivra-kontrakt.md).
CONTENT_SIZE_LIMIT = 1_000_000
CONTENT_SIZE_LIMIT_RESPONSIVE = 2_000_000
# Other endpoints take up to 10 MB (HTTP 413 above that).
PAYLOAD_SIZE_LIMIT = 10_000_000

TIMEOUT = 30

# Kivra's error codes the spec names (design D9). Anything else shows the
# long_message from Kivra.
# Plain strings: translating at import time gives "no translation language
# detected" warnings; the message is translated when it is used.
ERROR_MESSAGES = {
    '40001': "Kivra rejected the content because a field is invalid.",
    '40009': "The personal identity number has the wrong format. "
             "Kivra wants YYYYMMDDnnnn without a hyphen.",
    '40012': "The content type is not allowed.",
    '40024': "The recipient has no Kivra account.",
    '40028': "The file type is not allowed.",
    '40044': "The OCR reference is not valid.",
    '42900': "Too many requests to Kivra. Try again later.",
}


class KivraError(UserError):
    """A Kivra response that was not 2xx."""

    def __init__(self, message, code=None, correlation_id=None, details=None,
                 http_status=None, payload=None):
        super().__init__(message)
        self.kivra_code = code
        self.correlation_id = correlation_id
        self.details = details or []
        self.http_status = http_status
        self.payload = payload or {}

    def is_retryable(self):
        """5xx is safe to retry, 4xx is a problem with the request."""
        return bool(self.http_status and self.http_status >= 500)


class KivraSizeError(UserError):
    """The payload is larger than Kivra accepts (raised before any call)."""


class L10nSeKivraClient(models.AbstractModel):
    _name = 'l10n_se_kivra.client'
    _description = 'Kivra Tenant API Client'

    # ── Sizes ──────────────────────────────────────────────────────────

    @staticmethod
    def payload_size(payload):
        """Size in bytes of the JSON that will be sent."""
        return len(json.dumps(payload).encode('utf-8'))

    @classmethod
    def check_content_size(cls, payload):
        """Raise before the call when the content is too large."""
        has_responsive = any(
            part.get('responsive_part') for part in (payload.get('parts') or []))
        limit = (CONTENT_SIZE_LIMIT_RESPONSIVE if has_responsive
                 else CONTENT_SIZE_LIMIT)
        size = cls.payload_size(payload)
        if size >= limit:
            raise KivraSizeError(_(
                "The Kivra content is %(size)s bytes; the limit is "
                "%(limit)s bytes. Reduce the content (fewer or smaller "
                "attachments).", size=size, limit=limit))
        return size

    # ── Errors ─────────────────────────────────────────────────────────

    @staticmethod
    def parse_error(response):
        """Parse a Kivra error body into a `KivraError`."""
        code = correlation_id = None
        details = []
        payload = {}
        try:
            payload = response.json()
        except ValueError:
            payload = {}
        if isinstance(payload, dict):
            code = str(payload.get('code') or '') or None
            details = payload.get('details') or []
            message = (payload.get('long_message')
                       or payload.get('short_message') or '')
        else:
            message = getattr(response, 'text', '') or ''
        headers = getattr(response, 'headers', {}) or {}
        code = code or headers.get('x-error-code')
        correlation_id = headers.get('x-correlation-id')
        known = ERROR_MESSAGES.get(code) if code else None
        known = _(known) if known else None
        text = _("Kivra returned an error (%(status)s).",
                 status=getattr(response, 'status_code', ''))
        parts = [known if known else message or text]
        if code:
            parts.append(_("Code: %s", code))
        if details:
            parts.append(_("Details: %s", json.dumps(details)))
        if correlation_id:
            parts.append(_("Correlation ID: %s", correlation_id))
        return KivraError('\n'.join(parts), code=code,
                          correlation_id=correlation_id, details=details,
                          http_status=getattr(response, 'status_code', None),
                          payload=payload)

    # ── Transport ──────────────────────────────────────────────────────

    def _http(self, connection, method, path, **kwargs):
        """One HTTP call; returns the response or raises `KivraError`."""
        if requests is None:  # pragma: no cover
            raise UserError(_("The 'requests' library is required."))
        url = '%s%s' % (connection.base_url.rstrip('/'), path)
        headers = kwargs.pop('headers', {}) or {}
        response = requests.request(
            method, url, timeout=kwargs.pop('timeout', TIMEOUT),
            headers=headers, **kwargs)
        if response.status_code >= 400:
            raise self.parse_error(response)
        return response

    # ── Auth ───────────────────────────────────────────────────────────

    def get_token(self, connection, force=False):
        """The access token, cached on the connection until it expires."""
        if not force and connection.access_token and \
                connection.token_expires_at and \
                connection.token_expires_at > self._now():
            return connection.access_token
        auth = base64.b64encode(
            ('%s:%s' % (connection.client_id or '',
                        connection.client_secret or '')).encode('utf-8')
        ).decode('ascii')
        response = self._http(
            connection, 'POST', '/v1/auth',
            headers={'Authorization': 'Basic %s' % auth},
            data={'grant_type': 'client_credentials'})
        data = response.json()
        token = data.get('access_token')
        expires_in = int(data.get('expires_in') or 0)
        connection.sudo().write({
            'access_token': token,
            'token_expires_at': self._now() + timedelta(seconds=expires_in)
            if expires_in else False,
        })
        return token

    @staticmethod
    def _now():
        return fields.Datetime.now()

    def _auth_headers(self, connection):
        return {
            'Authorization': 'Bearer %s' % self.get_token(connection),
            'Content-Type': 'application/json',
        }

    # ── Content ────────────────────────────────────────────────────────

    def post_content(self, connection, payload, token_retry=True):
        """POST the content payload; returns `(content_key, response)`."""
        self.check_content_size(payload)
        path = '/v2/tenant/%s/content' % (connection.tenant_key or '')
        try:
            response = self._http(
                connection, 'POST', path, data=json.dumps(payload),
                headers=self._auth_headers(connection))
        except KivraError as error:
            # A token Kivra rejects is renewed once before we give up.
            if token_retry and getattr(error, 'http_status', None) == 401:
                self.get_token(connection, force=True)
                return self.post_content(connection, payload,
                                         token_retry=False)
            raise
        key = response.headers.get('kivra-objkey')
        return key, response

    # ── Recipient matching ─────────────────────────────────────────────

    def _match(self, connection, endpoint, values):
        if not values:
            return []
        path = '/v2/tenant/%s/%s' % (connection.tenant_key or '', endpoint)
        response = self._http(
            connection, 'POST', path,
            data=json.dumps({'list': list(values)}),
            headers=self._auth_headers(connection))
        data = response.json() if response.content else {}
        return data.get('list') or []

    def match_verified_email(self, connection, emails):
        """The email addresses Kivra recognises (verified, not opted out)."""
        return self._match(connection, 'usermatch/verified_email', emails)

    def match_ssn(self, connection, ssns):
        """The personal identity numbers Kivra recognises."""
        return self._match(connection, 'usermatch/ssn', ssns)

    def match_vatnr(self, connection, vat_numbers):
        """Company VAT numbers (for the future accounting.invoice flow)."""
        return self._match(connection, 'companymatch/vatnr', vat_numbers)

    # ── Webhooks ───────────────────────────────────────────────────────

    def create_webhook(self, connection, url, cid_filter=None, tkey_filter=None,
                       types=('instant', 'bank', 'autogiro'),
                       events=('scheduled', 'settled', 'failed', 'declined')):
        body = {
            'url': url,
            'types': list(types),
            'events': list(events),
        }
        if cid_filter:
            body['cid_filter'] = cid_filter
        if tkey_filter:
            body['tkey_filter'] = tkey_filter
        response = self._http(
            connection, 'POST', '/v2/webhooks/payments',
            data=json.dumps(body), headers=self._auth_headers(connection))
        return response.json()

    def list_webhooks(self, connection):
        response = self._http(
            connection, 'GET', '/v2/webhooks/payments',
            headers=self._auth_headers(connection))
        return response.json()

    def delete_webhook(self, connection, definition_id):
        self._http(
            connection, 'DELETE', '/v2/webhooks/payments/%s' % definition_id,
            headers=self._auth_headers(connection))
        return True

    def test_webhook(self, connection, definition_id):
        response = self._http(
            connection, 'POST',
            '/v2/webhooks/payments/%s/test' % definition_id,
            headers=self._auth_headers(connection))
        return response.json() if response.content else {}
