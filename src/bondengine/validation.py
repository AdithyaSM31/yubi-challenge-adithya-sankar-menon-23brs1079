from __future__ import annotations

from datetime import date
from decimal import Decimal

from bondengine.domain import (
    BusinessDayConvention,
    DayCount,
    TermSheet,
    YieldConvention,
)
from bondengine.errors import InvalidTermSheet

_VALID_FREQUENCIES = frozenset({1, 2, 4, 12})


def validate_term_sheet(term: TermSheet) -> None:
    if not isinstance(term.bond_id, str) or not term.bond_id.strip():
        raise InvalidTermSheet(f"bond_id: must be a non-empty string (got {term.bond_id!r})")

    if not isinstance(term.coupon_rate, Decimal) or not term.coupon_rate.is_finite():
        raise InvalidTermSheet(f"coupon_rate: must be a finite Decimal (got {term.coupon_rate!r})")
    if not (Decimal("0") <= term.coupon_rate < Decimal("1")):
        raise InvalidTermSheet(f"coupon_rate: must be in [0, 1) (got {term.coupon_rate})")

    if type(term.frequency) is not int or term.frequency not in _VALID_FREQUENCIES:
        raise InvalidTermSheet(
            f"frequency: must be one of 1, 2, 4, 12 (got {term.frequency!r})"
        )

    if type(term.issue_date) is not date:
        raise InvalidTermSheet(f"issue_date: must be a date (got {term.issue_date!r})")
    if type(term.maturity_date) is not date:
        raise InvalidTermSheet(f"maturity_date: must be a date (got {term.maturity_date!r})")

    i = term.issue_date
    m = term.maturity_date
    if i >= m:
        raise InvalidTermSheet(
            f"maturity_date: must be after issue_date {i} (got {m})"
        )
    if (m.year, m.month, m.day) > (i.year + 100, i.month, i.day):
        raise InvalidTermSheet(
            f"maturity_date: tenor must be <= 100 years from issue_date {i} (got {m})"
        )

    if not isinstance(term.day_count, DayCount):
        raise InvalidTermSheet(f"day_count: must be a DayCount (got {term.day_count!r})")

    if not isinstance(term.yield_convention, YieldConvention):
        raise InvalidTermSheet(
            f"yield_convention: must be a YieldConvention (got {term.yield_convention!r})"
        )

    if not isinstance(term.payment_convention, BusinessDayConvention):
        raise InvalidTermSheet(
            f"payment_convention: must be a BusinessDayConvention (got {term.payment_convention!r})"
        )

    if not isinstance(term.maturity_convention, BusinessDayConvention):
        raise InvalidTermSheet(
            f"maturity_convention: must be a BusinessDayConvention (got {term.maturity_convention!r})"
        )

    if not isinstance(term.calendar, str) or not term.calendar.strip():
        raise InvalidTermSheet(f"calendar: must be a non-empty string (got {term.calendar!r})")

    if type(term.end_of_month) is not bool:
        raise InvalidTermSheet(f"end_of_month: must be a bool (got {term.end_of_month!r})")

    if type(term.settlement_lag) is not int or not (0 <= term.settlement_lag <= 5):
        raise InvalidTermSheet(
            f"settlement_lag: must be an integer in [0, 5] (got {term.settlement_lag!r})"
        )

    if type(term.ex_coupon_days) is not int or not (0 <= term.ex_coupon_days <= 30):
        raise InvalidTermSheet(
            f"ex_coupon_days: must be an integer in [0, 30] (got {term.ex_coupon_days!r})"
        )

    if not isinstance(term.amortization, tuple):
        raise InvalidTermSheet(
            f"amortization: must be a tuple of (date, Decimal) pairs (got {term.amortization!r})"
        )

    total_amort = Decimal("0")
    prev_amort_date: date | None = None
    for entry in term.amortization:
        if not isinstance(entry, tuple) or len(entry) != 2:
            raise InvalidTermSheet(
                f"amortization: each entry must be (date, Decimal) (got {entry!r})"
            )
        amort_date, amount = entry
        if type(amort_date) is not date or not (i < amort_date < m):
            raise InvalidTermSheet(
                f"amortization: date must be strictly between issue_date and maturity_date (got {amort_date!r})"
            )
        if prev_amort_date is not None and amort_date <= prev_amort_date:
            raise InvalidTermSheet(
                f"amortization: dates must be strictly increasing (got {amort_date} after {prev_amort_date})"
            )
        if not isinstance(amount, Decimal) or not amount.is_finite() or amount <= Decimal("0"):
            raise InvalidTermSheet(
                f"amortization: amount must be a finite Decimal > 0 (got {amount!r})"
            )
        total_amort += amount
        prev_amort_date = amort_date

    if total_amort >= Decimal("100"):
        raise InvalidTermSheet(
            f"amortization: total principal repaid must be < 100 (got {total_amort})"
        )

    if not isinstance(term.call_schedule, tuple):
        raise InvalidTermSheet(
            f"call_schedule: must be a tuple of (date, Decimal) pairs (got {term.call_schedule!r})"
        )

    prev_call_date: date | None = None
    for entry in term.call_schedule:
        if not isinstance(entry, tuple) or len(entry) != 2:
            raise InvalidTermSheet(
                f"call_schedule: each entry must be (date, Decimal) (got {entry!r})"
            )
        call_date, price = entry
        if type(call_date) is not date or not (i < call_date < m):
            raise InvalidTermSheet(
                f"call_schedule: date must be strictly between issue_date and maturity_date (got {call_date!r})"
            )
        if prev_call_date is not None and call_date <= prev_call_date:
            raise InvalidTermSheet(
                f"call_schedule: dates must be strictly increasing (got {call_date} after {prev_call_date})"
            )
        if not isinstance(price, Decimal) or not price.is_finite() or price <= Decimal("0"):
            raise InvalidTermSheet(
                f"call_schedule: price must be a finite Decimal > 0 (got {price!r})"
            )
        prev_call_date = call_date
