# -*- coding: utf-8 -*-
# Copyright (C) 2026 Vertel Sverige AB
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).
"""Validation of a payout request before any file is written.

The rules are Skatteverket's ("Regler för att importera fil till Rot & rut",
Villkor för rot- och rutavdrag 2026.14). Everything that can be checked
locally is checked here; what only the e-service knows (the buyer's
remaining annual ceiling) is not.
"""

import datetime
import re

from odoo import _
from odoo.exceptions import ValidationError

MAX_ARENDEN = 100

#: Date of the payment must not be in the future.
def parse_date(value):
    if isinstance(value, str):
        return datetime.date.fromisoformat(value)
    return value


def validate_request(moves, today=None):
    """Raise ValidationError on the first rule the selection breaks.

    :param moves: account.move recordset — the selected invoices
    :param today: the date to compare payment dates against
    """
    today = today or datetime.date.today()
    if not moves:
        raise ValidationError(_("Select at least one invoice."))
    if len(moves) > MAX_ARENDEN:
        raise ValidationError(_(
            "A payout request can hold at most %(max)s invoices. Split the "
            "selection into several files.", max=MAX_ARENDEN))

    types = set()
    for move in moves:
        if not move.is_rotrut:
            raise ValidationError(_(
                "%(move)s is not on a ROT/RUT journal.",
                move=move.display_name))
        if not move.rotrut_work_lines:
            raise ValidationError(_(
                "%(move)s has no ROT/RUT work line.", move=move.display_name))
        codes = move.rotrut_work_lines.mapped('rotrut_code_id')
        types.update(codes.mapped('request_type'))

    if len(types) > 1:
        raise ValidationError(_(
            "ROT, RUT and green technology cannot be mixed in one request. "
            "The selection contains: %(types)s.", types=", ".join(sorted(types))))

    for move in moves:
        _validate_move(move, today)
    return True


def _validate_move(move, today):
    # The invoice number is the FakturaNr matched by the decision file, and
    # a draft has none (Odoo assigns it at posting). A payout is for a paid
    # invoice, so it is posted by then.
    if move.state != 'posted':
        raise ValidationError(_(
            "%(move)s is not posted. A payout request needs the invoice "
            "number, which Odoo assigns when the invoice is posted.",
            move=move.display_name))

    if move.rotrut_payment_date and move.rotrut_payment_date > today:
        raise ValidationError(_(
            "%(move)s: the payment date %(date)s is in the future.",
            move=move.display_name, date=move.rotrut_payment_date))

    if not move.rotrut_payment_date:
        raise ValidationError(_(
            "%(move)s: a payment date is required for the payout request.",
            move=move.display_name))

    requested = int(round(move.rotrut_requested_amount or 0.0))
    paid = int(round(move.rotrut_paid_amount or 0.0))
    workcost = int(round(move.rotrut_workcost or 0.0))

    if requested < 0 or paid < 0:
        raise ValidationError(_(
            "%(move)s: the amounts cannot be negative.",
            move=move.display_name))

    if requested > paid:
        raise ValidationError(_(
            "%(move)s: the requested amount (%(req)s) is larger than the "
            "paid amount (%(paid)s).", move=move.display_name,
            req=requested, paid=paid))

    if workcost and requested + paid > workcost:
        raise ValidationError(_(
            "%(move)s: requested + paid (%(total)s) exceeds the work cost "
            "(%(work)s).", move=move.display_name,
            total=requested + paid, work=workcost))

    if move.rotrut_workcost and not workcost:
        raise ValidationError(_(
            "%(move)s: the work cost must be whole kronor.",
            move=move.display_name))

    _validate_buyer(move)


def _validate_buyer(move):
    """The buyer must be identified and not the same as the executor."""
    partner = move.partner_id
    buyer, is_person = buyer_identifier(partner)
    if not buyer:
        raise ValidationError(_(
            "%(move)s: the buyer %(partner)s has no personal or organisa-"
            "tion number. It is needed for the payout request.",
            move=move.display_name, partner=partner.display_name))

    executor = executor_identifier(move)
    if executor and normalise(buyer) == normalise(executor):
        raise ValidationError(_(
            "%(move)s: the buyer and the executor have the same number "
            "(%(number)s). A buyer cannot be the executor.",
            move=move.display_name, number=buyer))

    if is_person:
        age = age_in_year(buyer, move.rotrut_payment_date)
        if age is not None and age < 18:
            raise ValidationError(_(
                "%(move)s: the buyer must be at least 18 years old in the "
                "payment year (born %(number)s).",
                move=move.display_name, number=buyer))


def buyer_identifier(partner):
    """Return (identifier, is_person) for the buyer.

    ``partner_ssn`` (optional) carries the personal number; a company has
    an organisation number in ``company_registry`` or a VAT number.
    """
    ssn = partner.social_sec_nr if 'social_sec_nr' in partner._fields else False
    if ssn:
        return ssn, True
    if partner.company_registry:
        return partner.company_registry, False
    if partner.vat:
        return partner.vat, False
    return False, False


def executor_identifier(move):
    company = move.company_id
    return company.rotrut_orgnr or company.company_registry or company.vat or False


def normalise(identifier):
    return re.sub(r'\D', '', identifier or '')


def age_in_year(identifier, when):
    """Age the buyer turns during the payment year, or None."""
    digits = normalise(identifier)
    if len(digits) == 12:
        yy, mm, dd = digits[:4], digits[4:6], digits[6:8]
    elif len(digits) == 10:
        yy, mm, dd = digits[:2], digits[2:4], digits[4:6]
    else:
        return None
    try:
        year = int(yy)
        month = int(mm)
        day = int(dd)
    except ValueError:
        return None
    if len(digits) == 10:
        # A 10-digit personal number is 19xx when the year is >= 30.
        year += 1900 if year >= 30 else 2000
    ref = when or datetime.date.today()
    try:
        born = datetime.date(year, month, day)
    except ValueError:
        return None
    return ref.year - born.year
