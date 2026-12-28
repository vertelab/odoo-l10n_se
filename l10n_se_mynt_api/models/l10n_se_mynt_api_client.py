# -*- coding: utf-8 -*-
# Copyright 2026 Vertel Sverige AB (https://vertel.se)
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl.html).
"""Thin client for Mynt's Partner API.

The client knows nothing about Odoo models: it takes a connection (for the
base URL and the token), builds the request, maps the HTTP status and
returns plain dicts. Unknown fields in a response are ignored and the field
order is never relied on.
"""
import json
import logging

import requests

from odoo import _, api, models
from odoo.exceptions import UserError, ValidationError

_logger = logging.getLogger(__name__)

# Contract: 201 created, 200 already there (retry), 409 same externalId but
# other properties, 4xx a request error that is not retried, 5xx and network
# errors are retryable.
CREATED = 'created'
EXISTS = 'exists'
CONFLICT = 'conflict'
REQUEST_ERROR = 'request_error'
SERVER_ERROR = 'server_error'
NETWORK_ERROR = 'network_error'

# ISO 20022's external code list for a unit of measure. The examples are the
# ones Mynt's documentation lists; the list is open, so any code from the ISO
# list is accepted and only obviously unknown values are refused.
ISO20022_UNITS = (
    'KILO', 'PIEC', 'METR', 'LITR', 'HOUR', 'KMET', 'TONS', 'GRAM',
    'SQMI', 'MTRQ', 'MTQ', 'LTR', 'DAY', 'MON', 'WEEK', 'YEAR', 'SET',
)

# A transaction payload carries a currency code per amount.
P2P_PATH = '/v1/p2p/transactions'
COMPANY_PATH = '/v1/companies'
PERSON_PATH = '/v1/people'
ONBOARDING_URL_PATH = '/v1/companies/generate-onboarding-url'
DEPOSIT_INFO_PATH = '/v1/companies/deposit-info'


class L10nSeMyntApiClient(models.AbstractModel):
    _name = 'l10n_se_mynt_api.client'
    _description = 'Mynt Partner API Client'

    # ── Request plumbing ──────────────────────────────────────────────

    @api.model
    def base_url(self, connection):
        """The API root of the connection's environment (never both)."""
        return (connection.base_url or '').rstrip('/')

    @api.model
    def onboarding_base_url(self, connection):
        return (connection.onboarding_base_url or '').rstrip('/')

    @api.model
    def headers(self, connection):
        return {
            'partner-api-token': connection.partner_api_token or '',
            'Content-Type': 'application/json',
            'Accept': 'application/json',
        }

    @api.model
    def request(self, connection, method, path, payload=None, external_id=None,
                timeout=30):
        """Make one call and return ``{outcome, status, data, externalId}``.

        ``external_id`` is sent as the body's ``externalId`` for creating
        calls; it is the caller's job to have saved it locally first. The
        outcome is one of the module-level strings.
        """
        url = self.base_url(connection) + path
        body = dict(payload or {})
        if external_id is not None:
            body['externalId'] = external_id
        try:
            response = requests.request(
                method, url, headers=self.headers(connection),
                data=json.dumps(body) if body else None, timeout=timeout)
        except requests.RequestException as exc:
            _logger.warning("Mynt network error %s %s: %s", method, path, exc)
            return {
                'outcome': NETWORK_ERROR, 'status': 0, 'data': None,
                'input_external_id': external_id, 'error': str(exc),
            }
        data = None
        if response.content:
            try:
                data = response.json()
            except ValueError:
                data = None
        return self.map_response(method, path, response.status_code, data,
                                 external_id)

    @api.model
    def map_response(self, method, path, status, data, external_id=None):
        """Map an HTTP status onto the contract's outcome."""
        if status == 201:
            outcome = CREATED
        elif status in (200, 204):
            # Mynt answers 200, 201 or 204 to a webhook, and 200/204 to an
            # update — all three are success.
            outcome = EXISTS
        elif status == 409:
            outcome = CONFLICT
        elif 400 <= status < 500:
            outcome = REQUEST_ERROR
        else:
            outcome = SERVER_ERROR
        if outcome == CONFLICT:
            _logger.warning(
                "Mynt conflict on %s %s for externalId %s — no new id is "
                "generated automatically", method, path, external_id)
        return {
            'outcome': outcome, 'status': status, 'data': data or {},
            'input_external_id': external_id,
        }

    @api.model
    def retryable(self, result):
        """Only 5xx and network errors may be retried with the same id."""
        return result.get('outcome') in (SERVER_ERROR, NETWORK_ERROR)

    @api.model
    def resource_id(self, data):
        """Pick the Mynt id out of a response without relying on order.

        The contract says the resource carries its id; different resources
        name it differently.
        """
        if not isinstance(data, dict):
            return None
        for key in ('id', 'companyId', 'personId', 'cardId', 'transactionId'):
            if data.get(key):
                return data[key]
        return None

    @api.model
    def _check_result(self, result):
        if result['outcome'] == CONFLICT:
            raise UserError(_(
                "Mynt reports a conflict for externalId %s: the id is "
                "already used with other properties. No new id is generated "
                "automatically.",
                result.get('input_external_id')))
        if result['outcome'] == REQUEST_ERROR:
            raise UserError(_(
                "Mynt rejected the request (%(status)s): %(error)s",
                status=result['status'],
                error=json.dumps(result.get('data'))[:500]))
        if result['outcome'] in (SERVER_ERROR, NETWORK_ERROR):
            raise UserError(_(
                "Mynt could not be reached or failed (%(status)s). Retry with "
                "the same externalId.",
                status=result['status']))

    # ── Resources ─────────────────────────────────────────────────────

    @api.model
    def create_company(self, connection, external_id, payload):
        result = self.request(
            connection, 'POST', COMPANY_PATH, payload, external_id=external_id)
        self._check_result(result)
        company_id = result['data'].get('companyId') or self.resource_id(result['data'])
        return company_id, result

    @api.model
    def create_person(self, connection, external_id, payload):
        result = self.request(
            connection, 'POST', PERSON_PATH, payload, external_id=external_id)
        self._check_result(result)
        person_id = result['data'].get('personId') or self.resource_id(result['data'])
        return person_id, result

    @api.model
    def invite_person(self, connection, external_id):
        """Send the invitation e-mail (an update, so the externalId is the
        person's — an invitation never creates a new person)."""
        result = self.request(
            connection, 'POST', '%s/%s/invite' % (PERSON_PATH, external_id),
            {'externalId': external_id})
        self._check_result(result)
        return result

    @api.model
    def generate_onboarding_url(self, connection):
        """GET the onboarding link. The host is its own field (Q1)."""
        result = self.request(
            connection, 'GET', ONBOARDING_URL_PATH)
        self._check_result(result)
        url = (result['data'].get('url')
               or result['data'].get('onboardingUrl')
               or result['data'].get('link'))
        return url, result

    @api.model
    def send_onboarding_people(self, connection, onboarding_url, people):
        """POST the employee list to the generated link.

        ``people`` is a list of ``{externalId, name}``.
        """
        result = self.requests_post(onboarding_url, connection, {
            'people': [{'externalId': p['externalId'], 'name': p['name']}
                       for p in people],
        })
        self._check_result(result)
        return result

    @api.model
    def requests_post(self, url, connection, payload, timeout=30):
        """A POST to an absolute URL (the onboarding link is absolute)."""
        try:
            response = requests.post(
                url, headers=self.headers(connection),
                data=json.dumps(payload), timeout=timeout)
        except requests.RequestException as exc:
            return {'outcome': NETWORK_ERROR, 'status': 0, 'data': None,
                    'error': str(exc)}
        data = None
        if response.content:
            try:
                data = response.json()
            except ValueError:
                data = None
        return self.map_response('POST', url, response.status_code, data)

    @api.model
    def fetch_file(self, connection, handle):
        """Download a receipt handle. Returns the bytes, or False."""
        url = handle if handle.startswith('http') else (
            self.base_url(connection) + '/v1/files/' + handle)
        try:
            response = requests.get(url, headers=self.headers(connection),
                                    timeout=30)
        except requests.RequestException:
            return False
        if response.status_code != 200:
            return False
        return response.content

    @api.model
    def get_deposit_info(self, connection):
        """``null`` means "no top-up yet" (KYC not approved) — not an error."""
        result = self.request(connection, 'GET', DEPOSIT_INFO_PATH)
        self._check_result(result)
        return result['data'] or None, result

    @api.model
    def create_p2p(self, connection, person_id, amount, unit, description=''):
        """Create an internal P2P transaction.

        The amount is signed and the unit is an ISO 20022 unit of measure;
        an unknown unit is refused before the call.
        """
        if unit not in ISO20022_UNITS:
            raise ValidationError(_(
                "The unit %s is not an ISO 20022 unit of measure.", unit))
        payload = {
            'personId': person_id,
            'amount': amount,
            'unit': unit,
            'description': description,
        }
        result = self.request(connection, 'POST', P2P_PATH, payload)
        self._check_result(result)
        return result

    @api.model
    def check_kyc(self, connection):
        """Read the KYC/credit status from Mynt (never set locally)."""
        result = self.request(connection, 'GET', '/v1/companies/kyc')
        self._check_result(result)
        return result['data'], result
