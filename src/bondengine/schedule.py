from __future__ import annotations

from calendar import monthrange
from datetime import date
from decimal import Decimal

from bondengine.calendar import HolidayCalendar
from bondengine.daycount import year_fraction
from bondengine.domain import CouponPeriod, DayCount, TermSheet
from bondengine.errors import InvalidTermSheet
from bondengine.precision import engine_context
from bondengine.validation import validate_term_sheet


def add_months(anchor: date, months: int, end_of_month: bool) -> date:
    total = anchor.year * 12 + (anchor.month - 1) + months
    y, m0 = divmod(total, 12)
    m = m0 + 1
    last = monthrange(y, m)[1]
    if end_of_month and anchor.day == monthrange(anchor.year, anchor.month)[1]:
        return date(y, m, last)
    return date(y, m, min(anchor.day, last))


def generate_schedule(term: TermSheet, cal: HolidayCalendar) -> tuple[CouponPeriod, ...]:
    validate_term_sheet(term)
    if cal.name != term.calendar:
        raise ValueError(
            f"Calendar mismatch: term sheet specifies {term.calendar!r}, got {cal.name!r}"
        )

    step = 12 // term.frequency
    collected: list[date] = []
    k = 0
    while True:
        d_k = add_months(term.maturity_date, -k * step, term.end_of_month)
        if d_k <= term.issue_date:
            quasi_start = d_k
            break
        collected.append(d_k)
        k += 1

    boundaries = [term.issue_date, *reversed(collected)]
    is_short_stub = quasi_start != term.issue_date

    amort_map = dict(term.amortization)
    period_ends = set(boundaries[1:])
    for amort_date in amort_map:
        if amort_date not in period_ends:
            raise InvalidTermSheet(
                f"amortization: date {amort_date} does not match any coupon accrual_end date"
            )
    for call_date, _ in term.call_schedule:
        if call_date not in period_ends:
            raise InvalidTermSheet(
                f"call_schedule: date {call_date} does not match any coupon accrual_end date"
            )

    periods: list[CouponPeriod] = []
    n_periods = len(boundaries) - 1
    with engine_context():
        total_amort = sum(amort_map.values(), Decimal(0))
        notional = Decimal(100)

        for i in range(n_periods):
            accrual_start = boundaries[i]
            accrual_end = boundaries[i + 1]
            is_last = i == n_periods - 1

            conv = term.maturity_convention if is_last else term.payment_convention
            payment_date = cal.adjust(accrual_end, conv)

            if is_last:
                principal = Decimal(100) - total_amort
            else:
                principal = amort_map.get(accrual_end, Decimal(0))

            period_ref_start = quasi_start if (i == 0 and is_short_stub) else accrual_start
            if i == 0 and is_short_stub and term.day_count == DayCount.ACT_ACT_ICMA:
                ref_start, ref_end = quasi_start, accrual_end
            else:
                ref_start, ref_end = accrual_start, accrual_end

            yf = year_fraction(
                term.day_count,
                accrual_start,
                accrual_end,
                period_start=ref_start,
                period_end=ref_end,
                frequency=term.frequency,
            )
            coupon = notional * term.coupon_rate * yf

            periods.append(
                CouponPeriod(
                    accrual_start=accrual_start,
                    accrual_end=accrual_end,
                    payment_date=payment_date,
                    notional=notional,
                    coupon=coupon,
                    principal=principal,
                    ref_start=period_ref_start,
                )
            )
            notional -= principal

    return tuple(periods)
