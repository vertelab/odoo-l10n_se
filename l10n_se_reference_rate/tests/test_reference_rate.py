# -*- coding: utf-8 -*-
# Copyright (C) 2026 Vertel Sverige AB
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).
"""Reference rate tests.

Every HTTP call is mocked. Riksbank rate limits its API to about one
request every five to ten seconds, so the suite must never reach the
network.
"""

from datetime import date
from unittest import mock

from odoo.exceptions import UserError
from odoo.tests.common import TransactionCase, tagged

_module_ns = "odoo.addons.l10n_se_reference_rate"
_file_ns = _module_ns + ".models.l10n_se_reference_rate"
_requests_get = _file_ns + ".requests.get"


class FakeResponse:
    """Minimal stand-in for requests.Response."""

    def __init__(self, status_code=200, payload=None, text=""):
        self.status_code = status_code
        self._payload = payload
        self.text = text

    def json(self):
        if self._payload is None:
            raise ValueError("no json body")
        return self._payload


@tagged("post_install", "-at_install", "l10n_se_reference_rate")
class TestReferenceRate(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Rate = cls.env["l10n_se.reference.rate"]

    def _patch_get(self, side_effect):
        patcher = mock.patch(_requests_get, side_effect=side_effect)
        get_mock = patcher.start()
        self.addCleanup(patcher.stop)
        sleep_patcher = mock.patch(_file_ns + ".time.sleep")
        self.sleep_mock = sleep_patcher.start()
        self.addCleanup(sleep_patcher.stop)
        return get_mock

    # ------------------------------------------------------------------
    # Get rate
    # ------------------------------------------------------------------

    def test_no_observation_returns_empty(self):
        """No rate known means an empty recordset, never a guess."""
        self.assertEqual(self.Rate.search([]), self.Rate)
        self.assertFalse(self.Rate.get_rate(date(2026, 6, 1)))

    def test_latest_observation_on_or_before_date(self):
        self.Rate.create({
            "date_from": date(2026, 1, 1),
            "date_to": date(2026, 6, 30),
            "value": 3.0,
        })
        self.Rate.create({
            "date_from": date(2026, 7, 1),
            "value": 2.0,
        })
        self.assertEqual(self.Rate.get_rate(date(2026, 1, 1)).value, 3.0)
        self.assertEqual(self.Rate.get_rate(date(2026, 6, 30)).value, 3.0)
        self.assertEqual(self.Rate.get_rate(date(2026, 7, 1)).value, 2.0)

    def test_half_year_switch(self):
        """The rate in force changes on 1 July."""
        self.Rate.create({
            "date_from": date(2026, 1, 1),
            "date_to": date(2026, 6, 30),
            "value": 3.0,
        })
        self.Rate.create({
            "date_from": date(2026, 7, 1),
            "value": 2.0,
        })
        self.assertEqual(self.Rate.get_rate(date(2026, 6, 30)).value, 3.0)
        self.assertEqual(self.Rate.get_rate(date(2026, 7, 1)).value, 2.0)

    def test_date_before_first_observation(self):
        self.Rate.create({
            "date_from": date(2026, 1, 1),
            "value": 3.0,
        })
        self.assertFalse(self.Rate.get_rate(date(2025, 12, 31)))

    # ------------------------------------------------------------------
    # Fetch
    # ------------------------------------------------------------------

    def test_fetch_creates_observations(self):
        self._patch_get(lambda url, timeout: FakeResponse(payload=[
            {"date": "2026-01-02", "value": 2.0},
            {"date": "2026-01-05", "value": 2.0},
            {"date": "2026-07-01", "value": 2.0},
        ]))
        created = self.Rate._fetch_reference_rates(
            date_from=date(2026, 1, 1), date_to=date(2026, 12, 31)
        )
        self.assertEqual(created, 3)
        self.assertEqual(len(self.Rate.search([])), 3)
        self.assertEqual(
            self.Rate.search([("source", "=", "api")]).mapped("value"),
            [2.0, 2.0, 2.0],
        )
        self.assertTrue(all(self.Rate.search([]).mapped("retrieved_at")))

    def test_fetch_never_overwrites_existing_value(self):
        """A stored rate is authoritative; a second fetch leaves it alone."""
        self.Rate.create({
            "date_from": date(2026, 1, 2),
            "value": 4.0,
            "source": "manual",
        })
        self._patch_get(lambda url, timeout: FakeResponse(payload=[
            {"date": "2026-01-02", "value": 2.0},
            {"date": "2026-07-01", "value": 2.0},
        ]))
        created = self.Rate._fetch_reference_rates(
            date_from=date(2026, 1, 1), date_to=date(2026, 12, 31)
        )
        self.assertEqual(created, 1)
        manual = self.Rate.search([("date_from", "=", date(2026, 1, 2))])
        self.assertEqual(manual.value, 4.0)
        self.assertEqual(manual.source, "manual")

    def test_url_points_at_seconds_series(self):
        get_mock = self._patch_get(lambda url, timeout: FakeResponse(payload=[]))
        self.Rate._fetch_reference_rates(
            date_from=date(2026, 1, 1), date_to=date(2026, 7, 1)
        )
        url = get_mock.call_args_list[0][0][0]
        self.assertEqual(
            url,
            "https://api.riksbank.se/swea/v1/Observations/SECBREFEFF"
            "/2026-01-01/2026-07-01",
        )

    def test_retry_on_429(self):
        """Three 429 answers in a row give a UserError after max attempts."""
        self._patch_get(lambda url, timeout: FakeResponse(
            status_code=429,
            payload={"message": "Try again in 3 seconds"},
        ))
        with self.assertRaises(UserError):
            self.Rate._fetch_reference_rates(
                date_from=date(2026, 1, 1), date_to=date(2026, 7, 1)
            )
        self.assertEqual(self.sleep_mock.call_count, 3)

    def test_retry_delay_from_body(self):
        response = FakeResponse(
            status_code=429, payload={"message": "Try again in 7 seconds"}
        )
        self.assertEqual(self.Rate._get_riksbank_retry_delay(response, 0), 7)

    def test_retry_delay_fallback(self):
        response = FakeResponse(status_code=429, payload={})
        self.assertEqual(self.Rate._get_riksbank_retry_delay(response, 0), 10)
        self.assertEqual(self.Rate._get_riksbank_retry_delay(response, 1), 20)

    def test_other_error_code_raises(self):
        self._patch_get(lambda url, timeout: FakeResponse(
            status_code=500, payload={"message": "boom"}
        ))
        with self.assertRaises(UserError):
            self.Rate._fetch_reference_rates(
                date_from=date(2026, 1, 1), date_to=date(2026, 7, 1)
            )

    # ------------------------------------------------------------------
    # Cron
    # ------------------------------------------------------------------

    def test_cron_logs_and_changes_nothing_on_error(self):
        """An API error is logged; stored observations stay untouched."""
        self.Rate.create({
            "date_from": date(2026, 1, 1),
            "value": 3.0,
        })
        self._patch_get(lambda url, timeout: FakeResponse(
            status_code=500, payload={"message": "boom"}
        ))
        created = self.Rate._cron_fetch_reference_rates()
        self.assertEqual(created, 0)
        self.assertEqual(
            self.Rate.search([("date_from", "=", date(2026, 1, 1))]).value, 3.0
        )
        self.assertEqual(len(self.Rate.search([])), 1)
