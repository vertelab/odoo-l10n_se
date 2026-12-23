# -*- coding: utf-8 -*-
##############################################################################
#
#    Odoo, Open Source Enterprise Management Solution, third party addon
#    Copyright (C) 2026 Vertel Sverige AB (<https://vertel.se>).
#
#    This program is free software: you can redistribute it and/or modify
#    it under the terms of the GNU Affero General Public License as
#    published by the Free Software Foundation, either version 3 of the
#    License, or (at your option) any later version.
#
#    This program is distributed in the hope that it will be useful,
#    but WITHOUT ANY WARRANTY; without even the implied warranty of
#    MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the
#    GNU Affero General Public License for more details.
#
#    You should have received a copy of the GNU Affero General Public License
#    along with this program. If not, see <http://www.gnu.org/licenses/>.
#
##############################################################################
"""Riksbank's reference rate (referensränta) as stored observations.

The reference rate is set by the Riksbank half-yearly (1 January and
1 July, Räntelag 1975:635 9 §). It is the policy rate at the end of the
previous half year, rounded up to the nearest half per cent.

Source: Riksbank's SWEA API, series ``SECBREFEFF``. The API returns one
observation per banking day; the value is constant within each half year.
We store the observations as they come and look the rate up by date, so
there is no half-year inference to get wrong.
"""

import logging
import time
from datetime import date, timedelta

import requests

from odoo import api, fields, models, _
from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)

#: Riksbank allows roughly one request every five to ten seconds.
RIKSBANK_REQUEST_DELAY = 8

#: Attempts when Riksbank answers 429.
RIKSBANK_MAX_ATTEMPTS = 3

#: Fallback wait when the 429 body carries no usable retry hint.
RIKSBANK_DEFAULT_RETRY_DELAY = 10

#: Series holding the reference rate (referensräntan).
RIKSBANK_REFERENCE_RATE_SERIES = "SECBREFEFF"

#: The series starts 1 July 2002. Never ask for dates before that.
RIKSBANK_SERIES_START = date(2002, 7, 1)


class L10nSeReferenceRate(models.Model):
    _name = "l10n_se.reference.rate"
    _description = "Swedish reference rate (Riksbank SECBREFEFF)"
    _order = "date_from desc"
    _rec_name = "date_from"

    date_from = fields.Date(
        string="Valid from",
        required=True,
        index=True,
        help="The date this observation applies from. The rate is valid "
             "until the next observation's date.",
    )
    date_to = fields.Date(
        string="Valid to",
        help="Last day the observation applies. Filled in when the next "
             "observation is known.",
    )
    value = fields.Float(
        string="Rate (%)",
        digits=(7, 3),
        required=True,
        help="The reference rate in per cent, as published by the Riksbank.",
    )
    source = fields.Selection(
        selection=[("api", "Riksbank API"), ("manual", "Manual")],
        string="Source",
        required=True,
        default="api",
    )
    retrieved_at = fields.Datetime(
        string="Retrieved at",
        readonly=True,
    )

    _sql_constraints = [
        (
            "date_from_uniq",
            "unique(date_from)",
            "Only one reference rate observation can exist per date.",
        ),
    ]

    # ------------------------------------------------------------------
    # Lookup
    # ------------------------------------------------------------------

    @api.model
    def get_rate(self, date=None):
        """Return the reference rate in force on ``date``, or ``None``.

        The rate in force is the latest observation with
        ``date_from <= date``. ``None`` means no observation exists — the
        caller must not guess.
        """
        if not date:
            date = fields.Date.context_today(self)
        rate = self.search(
            [("date_from", "<=", date)],
            order="date_from desc",
            limit=1,
        )
        return rate or self.browse()

    # ------------------------------------------------------------------
    # Fetch from the Riksbank
    # ------------------------------------------------------------------

    @api.model
    def _fetch_reference_rates(self, date_from=None, date_to=None):
        """Fetch SECBREFEFF observations and upsert them.

        Never touches an existing observation: a rate that has been stored
        is authoritative (the snapshot on an invoice must not move). New
        dates are created, existing ones are left alone.

        :return: number of observations created
        """
        date_to = date_to or fields.Date.context_today(self)
        date_from = date_from or RIKSBANK_SERIES_START
        if date_from < RIKSBANK_SERIES_START:
            date_from = RIKSBANK_SERIES_START

        observations = self._request_observations(date_from, date_to)
        created = 0
        now = fields.Datetime.now()
        known = {
            rate.date_from
            for rate in self.search([("date_from", ">=", date_from)])
        }
        for observation in observations:
            obs_date = date.fromisoformat(observation["date"])
            if obs_date in known:
                continue
            value = observation.get("value")
            if value is None:
                continue
            self.create({
                "date_from": obs_date,
                "value": float(value),
                "source": "api",
                "retrieved_at": now,
            })
            known.add(obs_date)
            created += 1
        self._recompute_date_to()
        return created

    @api.model
    def _recompute_date_to(self):
        """Set date_to so each observation ends the day before the next."""
        rates = self.search([], order="date_from asc")
        for index, rate in enumerate(rates):
            if index + 1 < len(rates):
                nxt = rates[index + 1].date_from
                date_to = nxt - timedelta(days=1)
            else:
                date_to = False
            if rate.date_to != date_to:
                rate.date_to = date_to

    @api.model
    def _get_riksbank_url(self, path):
        base_url = (
            self.env["ir.config_parameter"]
            .sudo()
            .get_param("l10n_se_currency_riksbank.base_url")
            or "https://api.riksbank.se/swea/v1"
        )
        return f"{base_url.rstrip('/')}/{path}"

    @api.model
    def _request_observations(self, date_from, date_to):
        """GET the observation range, retrying on 429."""
        url = self._get_riksbank_url(
            f"Observations/{RIKSBANK_REFERENCE_RATE_SERIES}/"
            f"{date_from.isoformat()}/{date_to.isoformat()}"
        )
        payload = self._request_riksbank(url)
        if isinstance(payload, dict):
            return [payload]
        return payload or []

    @api.model
    def _request_riksbank(self, url):
        last_error = None
        for attempt in range(RIKSBANK_MAX_ATTEMPTS):
            try:
                response = requests.get(url, timeout=30)
            except requests.RequestException as error:
                raise UserError(
                    _("Could not reach Riksbank: %(error)s", error=error)
                ) from error

            if response.status_code == 429:
                delay = self._get_riksbank_retry_delay(response, attempt)
                _logger.info(
                    "Riksbank rate limit hit (attempt %s/%s), waiting %s s",
                    attempt + 1,
                    RIKSBANK_MAX_ATTEMPTS,
                    delay,
                )
                last_error = response
                time.sleep(delay)
                continue

            if response.status_code != 200:
                raise UserError(
                    _(
                        "Riksbank answered %(status)s for %(url)s",
                        status=response.status_code,
                        url=url,
                    )
                )
            return response.json()

        raise UserError(
            _(
                "Riksbank kept answering 429 Too Many Requests for %(url)s "
                "after %(attempts)s attempts. Try again later.",
                url=url,
                attempts=RIKSBANK_MAX_ATTEMPTS,
            )
        )

    @api.model
    def _get_riksbank_retry_delay(self, response, attempt):
        """Seconds to wait: the hint in the 429 body, else a growing wait."""
        import re

        try:
            message = response.json().get("message") or ""
        except ValueError:
            message = ""
        match = re.search(r"(\d+)\s*second", message, re.IGNORECASE)
        if match:
            return int(match.group(1))
        return RIKSBANK_DEFAULT_RETRY_DELAY * (attempt + 1)

    # ------------------------------------------------------------------
    # Cron
    # ------------------------------------------------------------------

    @api.model
    def _cron_fetch_reference_rates(self):
        """Daily cron: fill in observations that are missing.

        An API error is logged and changes nothing — the observations
        already stored stay exactly as they are.
        """
        today = fields.Date.context_today(self)
        try:
            created = self._fetch_reference_rates(date_to=today)
        except UserError as error:
            _logger.warning(
                "Reference rate fetch failed, nothing changed: %s", error
            )
            return 0
        if created:
            _logger.info("Reference rate: %s new observations", created)
        return created
