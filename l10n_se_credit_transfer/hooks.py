# Copyright 2026 Vertel Sverige AB (https://vertel.se)
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl.html).

import logging

from .models.account_payment_method import SE_PAYMENT_METHOD_CODES

_logger = logging.getLogger(__name__)

# Default payment modes created for the Swedish (ISO 20022) payment methods.
# A payment method without a payment mode cannot produce a payment order, so
# every installed SE method gets one out of the box. The mode is a starting
# point: the user picks the journal and fills in the bank agreement IDs.
#
#   payment method code, mode name
DEFAULT_MODES = (
    ("se_credit_transfer", "20022 Credit Transfer"),
    ("se_credit_transfer_20", "Swedbank MIG 2.0 Credit Transfer"),
    ("autogiro", "Autogiro"),
)


def _first_journal(env, company):
    """Return the company's first bank journal, if any."""
    return env["account.journal"].search(
        [("company_id", "=", company.id), ("type", "=", "bank")],
        limit=1,
    )


def _mode_vals(method, company, journal):
    """Values for the default mode of ``method``.

    The name carries no company name. A payment mode is already scoped to a
    company (``company_id``, and the multi-company record rule), so the name
    is the only thing the user reads in the list — "20022 Credit Transfer
    (SFA Sverige AB)" is noise in a single-company database and wrong the
    moment the mode is copied to another company.

    ``payment_order_ok`` is not a nicety: the payment order form's payment
    mode field only offers modes with it set, so a mode without it exists in
    the list but can never be picked when building an order — the method is
    dead configuration again, with a mode that looks right.
    """
    return {
        "name": dict(DEFAULT_MODES).get(method.code, method.name),
        "payment_method_id": method.id,
        "company_id": company.id,
        "bank_account_link": "fixed",
        "fixed_journal_id": journal.id,
        "payment_order_ok": True,
    }


def _ensure_payment_modes(env):
    """Make sure every SE payment method has at least one payment mode."""
    method_model = env["account.payment.method"].sudo()
    mode_model = env["account.payment.mode"].sudo()
    company_model = env["res.company"].sudo()

    methods = method_model.search(
        [
            ("code", "in", list(SE_PAYMENT_METHOD_CODES)),
            ("payment_type", "=", "outbound"),
        ]
    )
    if not methods:
        _logger.info(
            "l10n_se_credit_transfer: no Swedish payment methods found, "
            "nothing to link."
        )
        return

    for company in company_model.search([]):
        journal = _first_journal(env, company)
        if not journal:
            _logger.warning(
                "l10n_se_credit_transfer: company '%s' has no bank journal; "
                "create the payment modes for %s manually.",
                company.name,
                ", ".join(m.name for m in methods),
            )
            continue
        for code, mode_name in DEFAULT_MODES:
            method = methods.filtered(lambda m, c=code: m.code == c)[:1]
            if not method:
                continue
            if mode_model.search_count(
                [
                    ("payment_method_id", "=", method.id),
                    ("company_id", "=", company.id),
                ]
            ):
                continue
            mode_model.create(_mode_vals(method, company, journal))
            _logger.info(
                "l10n_se_credit_transfer: created payment mode '%s' for "
                "payment method '%s' (company %s).",
                mode_name,
                method.name,
                company.name,
            )


def _strip_company_from_mode_names(env):
    """Drop the "(Company AB)" suffix older versions put on the mode names.

    The hook used to name the mode "20022 Credit Transfer (SFA Sverige AB)". The
    name is company-scoped already, so the suffix is noise — and it leaks one
    customer's name into every database that installed the module. Only the
    exact suffix the hook itself wrote is removed; a name the user has edited
    is left alone.
    """
    mode_model = env["account.payment.mode"].sudo()
    modes = mode_model.search(
        [("payment_method_id.code", "in", list(SE_PAYMENT_METHOD_CODES))]
    )
    for mode in modes:
        suffix = " (%s)" % mode.company_id.name
        if mode.name and mode.name.endswith(suffix):
            clean = mode.name[: -len(suffix)]
            mode.name = clean
            _logger.info(
                "l10n_se_credit_transfer: renamed payment mode '%s' to '%s'.",
                mode.name,
                clean,
            )


def _ensure_payment_order_ok(env):
    """Make the SE modes selectable in a payment order.

    The payment order form filters the payment mode field on
    ``payment_order_ok``. A mode without it is invisible where the order is
    built, which is the same dead end the mode itself was meant to fix -- and
    it is inherited from the data file, so it is repaired, not reported.
    """
    mode_model = env["account.payment.mode"].sudo()
    modes = mode_model.search(
        [
            ("payment_method_id.code", "in", list(SE_PAYMENT_METHOD_CODES)),
            ("payment_order_ok", "=", False),
        ]
    )
    if modes:
        modes.write({"payment_order_ok": True})
        _logger.info(
            "l10n_se_credit_transfer: made %s payment mode(s) selectable in "
            "payment orders: %s",
            len(modes),
            ", ".join(modes.mapped("name")),
        )


def _ensure_agreement_flags(env):
    """Keep ``se_uses_agreement_ids`` in step with ``se_org_id_required``.

    The data records are ``noupdate="1"``, so a method installed before the
    agreement flag existed keeps the field default (True) even when it never
    asked for an organisation ID. Autogiro is the case that matters: it has
    no agreement IDs to fill in, and showing the fields on its mode is a trap.
    """
    method_model = env["account.payment.method"].sudo()
    for method in method_model.search([("code", "in", list(SE_PAYMENT_METHOD_CODES))]):
        if method.se_uses_agreement_ids and not method.se_org_id_required:
            method.se_uses_agreement_ids = False
            _logger.info(
                "l10n_se_credit_transfer: hid the agreement fields for "
                "payment method '%s' (it does not use an org ID).",
                method.name,
            )


def post_init_hook(env):
    """Link the Swedish payment methods to a payment mode on install."""
    _ensure_payment_modes(env)
    _ensure_payment_order_ok(env)
    _strip_company_from_mode_names(env)
    _ensure_agreement_flags(env)
