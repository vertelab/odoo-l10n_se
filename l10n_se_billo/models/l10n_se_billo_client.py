# Copyright 2026 Vertel Sverige AB (https://vertel.se)
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl.html).
"""Billo Sender API client.

Every call goes through a connection (`l10n_se_billo.connection`): the URLs
come from its environment, the token is cached on the connection with its
expiry (8 hours), and errors are parsed into `BilloError` with the codes
Billo's support asks for.

The contract is in `docs/billo-kontrakt.md`.
"""

import json
import logging
from datetime import timedelta

from odoo import _, fields, models
from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)

try:
    import requests
except ImportError:  # pragma: no cover
    requests = None

# Billo's content limit is 10 MB for the whole JSON object for one recipient
# (docs/billo-kontrakt.md). HTTP 413 above that.
CONTENT_SIZE_LIMIT = 10_000_000
# Per recipient and minute (docs/billo-kontrakt.md).
CONTENT_RATE_LIMIT = 50

TIMEOUT = 30

# Billo's error codes the contract names. Anything else shows the
# long_message from Billo. Plain strings: translating at import time gives
# "no translation language detected" warnings; translate when used.
ERROR_MESSAGES = {
    '40105': "The recipient cannot receive content from this tenant "
             "(opted out or inactive).",
    '413': "The content is too large for Billo.",
}


class BilloError(UserError):
    """A Billo response that was not 2xx."""

    def __init__(self, message, code=None, short_message=None,
                 long_message=None, http_status=None, payload=None):
        super().__init__(message)
        self.billo_code = code
        self.short_message = short_message
        self.long_message = long_message
        self.http_status = http_status
        self.payload = payload or {}

    def is_retryable(self):
        """5xx is safe to retry, 4xx is a problem with the request."""
        return bool(self.http_status and self.http_status >= 500)


class BilloSizeError(UserError):
    """The payload is larger than Billo accepts (raised before any call)."""


class L10nSeBilloClient(models.AbstractModel):
    _name = 'l10n_se_billo.client'
    _description = 'Billo Sender API Client'

    # ── Sizes ──────────────────────────────────────────────────────────

    @staticmethod
    def payload_size(payload):
        """Size in bytes of the JSON that will be sent."""
        return len(json.dumps(payload).encode('utf-8'))

    @classmethod
    def check_content_size(cls, payload):
        """Raise before the call when the content is too large."""
        size = cls.payload_size(payload)
        if size >= CONTENT_SIZE_LIMIT:
            raise BilloSizeError(_(
                "The Billo content is %(size)s bytes; the limit is "
                "%(limit)s bytes. Reduce the content (fewer or smaller "
                "attachments).", size=size, limit=CONTENT_SIZE_LIMIT))
        return size

    # ── Errors ─────────────────────────────────────────────────────────

    @staticmethod
    def parse_error(response):
        """Parse a Billo error body into a `BilloError`.

        Billo answers `{"code": 404, "short_message": "...",
        "long_message": "..."}`. 5xx and network errors are retryable,
        4xx are not.
        """
        code = short_message = long_message = None
        payload = {}
        try:
            payload = response.json()
        except ValueError:
            payload = {}
        if isinstance(payload, dict):
            code = str(payload.get('code') or '') or None
            short_message = payload.get('short_message')
            long_message = payload.get('long_message')
            message = long_message or short_message or ''
        else:
            message = getattr(response, 'text', '') or ''
        known = ERROR_MESSAGES.get(code) if code else None
        known = _(known) if known else None
        text = _("Billo returned an error (%(status)s).",
                 status=getattr(response, 'status_code', ''))
        parts = [known if known else message or text]
        if code:
            parts.append(_("Code: %s", code))
        if long_message and long_message != parts[0]:
            parts.append(long_message)
        return BilloError('\n'.join(parts), code=code,
                          short_message=short_message,
                          long_message=long_message,
                          http_status=getattr(response, 'status_code', None),
                          payload=payload)

    # ── Transport ──────────────────────────────────────────────────────

    def _http(self, connection, method, path, **kwargs):
        """One HTTP call; returns the response or raises `BilloError`."""
        if requests is None:  # pragma: no cover
            raise UserError(_("The 'requests' library is required."))
        # The token endpoint lives on another host than the Sender API.
        url = (path if path.startswith('http')
               else '%s%s' % (connection.base_url.rstrip('/'), path))
        headers = kwargs.pop('headers', {}) or {}
        try:
            response = requests.request(
                method, url, timeout=kwargs.pop('timeout', TIMEOUT),
                headers=headers, **kwargs)
        except requests.exceptions.RequestException as error:
            # A network error is a retryable outcome (design D7).
            raise BilloError(
                _("Network error talking to Billo: %s", error),
                http_status=None) from error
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
        response = self._http(
            connection, 'POST',
            '%s/connect/token' % connection.identity_url.rstrip('/'),
            data={
                'grant_type': 'client_credentials',
                'client_id': connection.client_id or '',
                'client_secret': connection.client_secret or '',
            })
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
        """POST the content payload; returns `(object_key, response)`."""
        self.check_content_size(payload)
        path = '/v1/tenant/%s/content' % (connection.tenant_key or '')
        try:
            response = self._http(
                connection, 'POST', path, data=json.dumps(payload),
                headers=self._auth_headers(connection))
        except BilloError as error:
            # A token Billo rejects is renewed once before we give up.
            if token_retry and getattr(error, 'http_status', None) == 401:
                self.get_token(connection, force=True)
                return self.post_content(connection, payload,
                                         token_retry=False)
            raise
        key = response.headers.get('billo-objkey')
        return key, response

    # ── Recipient matching (task 3.1) ─────────────────────────────────

    def _match(self, connection, endpoint, field_name, values):
        if not values:
            return []
        path = '/v1/tenant/%s/%s' % (connection.tenant_key or '', endpoint)
        response = self._http(
            connection, 'POST', path,
            data=json.dumps({field_name: list(values)}),
            headers=self._auth_headers(connection))
        data = response.json() if response.content else {}
        return data.get(field_name) or []

    def match_ssn(self, connection, ssns):
        """The personal identity numbers Billo recognises (filtered list)."""
        return self._match(connection, 'usermatch', 'ssns', ssns)

    def match_upi(self, connection, upis):
        """The UPI identifiers Billo recognises."""
        return self._match(connection, 'usermatch/upi', 'upis', upis)

    def match_passport(self, connection, passports):
        """The passport numbers Billo recognises."""
        return self._match(connection, 'usermatch/passport', 'passports',
                           passports)

    def match_vatnr(self, connection, vat_numbers):
        """Company VAT numbers (for the future company flow)."""
        return self._match(connection, 'companymatch/vatnr', 'vatns',
                           vat_numbers)

    # ── Webhooks (task 6.3) ───────────────────────────────────────────

    def list_webhooks(self, connection):
        response = self._http(
            connection, 'GET', '/v1/webhook',
            headers=self._auth_headers(connection))
        return response.json() if response.content else []

    def put_webhooks(self, connection, subscriptions):
        """Replace the whole subscription list at Billo.

        Billo omits the secrets on a GET, so the caller fills the missing
        ones in from the connection before calling this.
        """
        response = self._http(
            connection, 'PUT', '/v1/webhook',
            data=json.dumps({'webhooks': list(subscriptions)}),
            headers=self._auth_headers(connection))
        return response.json() if response.content else {}

    def sync_webhook(self, connection,
                     events=('InvoiceRead', 'ReceiptRead', 'LetterRead',
                             'InvoicePaid')):
        """Read the subscriptions, keep ours and PUT the list back.

        The first subscription is set up by Billo support; a PUT without an
        existing configuration answers 404 (design D8).
        """
        subscriptions = self.list_webhooks(connection) or []
        if isinstance(subscriptions, dict):
            subscriptions = subscriptions.get('webhooks') or []
        changed = False
        for subscription in subscriptions:
            if not isinstance(subscription, dict):
                continue
            if not subscription.get('secret') and connection.webhook_secret:
                subscription['secret'] = connection.webhook_secret
            if connection.webhook_url and subscription.get('url') != \
                    connection.webhook_url:
                subscription['url'] = connection.webhook_url
            subscription.setdefault('events', list(events))
            subscription.setdefault('referenceId', connection.tenant_key)
            changed = True
        if not changed:
            raise UserError(_(
                "Billo has no webhook subscription for this tenant yet. "
                "Contact Billo to set the first one up."))
        return self.put_webhooks(connection, subscriptions)
