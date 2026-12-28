# Copyright 2026 Vertel Sverige AB (https://vertel.se)
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl.html).
"""The company's connections, the lookup order and the CAR client.

Design D2/D6. The CAR endpoint is whatever the bank or the technical
partner gave you — there is no public CAR API, so nothing is called until
`car_endpoint` and `car_token` are set (task 2.4).
"""

import json
import logging

from odoo import _, api, fields, models

_logger = logging.getLogger(__name__)

TIMEOUT = 20


class ResCompany(models.Model):
    _inherit = 'res.company'

    efaktura_connection_ids = fields.One2many(
        'l10n_se_efaktura.connection', 'company_id',
        string="e-faktura Connections")

    def _efaktura_connection(self, environment=None):
        """The active connection, preferably production unless asked."""
        self.ensure_one()
        connection = self.efaktura_connection_ids.filtered(
            lambda c: c.active and (environment is None
                                    or c.environment == environment))
        if not environment:
            # Production first: a live company sends live invoices.
            production = connection.filtered(
                lambda c: c.environment == 'production')[:1]
            return production or connection[:1]
        return connection[:1]

    def _efaktura_has_connection(self):
        """Task 6.3: no active connection makes the method inapplicable."""
        self.ensure_one()
        return bool(self._efaktura_connection())


class L10nSeEfakturaConnectionCar(models.Model):
    """The CAR adapter lives on the connection (task 2.4)."""

    _inherit = 'l10n_se_efaktura.connection'

    def _efaktura_car_lookup(self, partner):
        """Ask the configured endpoint about one partner.

        Task 2.4: no configuration ⇒ no call at all. `okänt` is a valid
        answer and stops the send — it is never an assumed `ja`.
        """
        self.ensure_one()
        if not self.car_active:
            _logger.info(
                "e-faktura: CAR is not configured on %s; no call made.",
                self.display_name)
            return 'okant'
        try:
            import requests
        except ImportError:  # pragma: no cover
            return 'okant'
        personnummer = partner._efaktura_ssn_digits()
        if not personnummer:
            return 'okant'
        try:
            response = requests.post(
                self.car_endpoint,
                json={
                    'personnummer': personnummer,
                    'company': self.company_id.id,
                },
                headers={
                    'Authorization': 'Bearer %s' % (self.car_token or ''),
                    'Accept': 'application/json',
                },
                timeout=TIMEOUT)
        except Exception as error:  # noqa: BLE001 - never blocks a send
            _logger.warning(
                "e-faktura: CAR lookup failed for %s: %s",
                partner.display_name, error)
            return 'okant'
        if response.status_code != 200:
            _logger.info("e-faktura: CAR answered %s.", response.status_code)
            return 'okant'
        try:
            payload = response.json()
        except ValueError:
            return 'okant'
        answer = payload.get('answer') if isinstance(payload, dict) else None
        if answer in ('ja', 'yes', True):
            return 'ja'
        if answer in ('nej', 'no', False):
            return 'nej'
        return 'okant'
