from __future__ import annotations

import dataclasses
from datetime import date, timedelta
from decimal import Decimal

from bondengine.calendar import HolidayCalendar
from bondengine.daycount import year_fraction
from bondengine.domain import BusinessDayConvention, Projection, TermSheet, YieldConvention
from bondengine.errors import InvalidTermSheet, SettlementOutOfRange, UnsupportedConvention
from bondengine.precision import engine_context
from bondengine.schedule import generate_schedule
from bondengine.validation import validate_term_sheet


def settlement_date(term: TermSheet, trade_date: date, cal: HolidayCalendar) -> date:
    validate_term_sheet(term)
    if cal.name != term.calendar:
        raise ValueError(
            f"Calendar mismatch: term sheet specifies {term.calendar!r}, got {cal.name!r}"
        )
    return cal.add_business_days(
        cal.adjust(trade_date, BusinessDayConvention.FOLLOWING),
        term.settlement_lag,
    )


def project(
    term: TermSheet,
    settle: date,
    cal: HolidayCalendar,
    redeem_at: tuple[date, Decimal] | None = None,
) -> Projection:
    with engine_context():
        periods = generate_schedule(term, cal)
        if redeem_at is not None:
            call_date, call_price = redeem_at
            cut = next(
                (i for i, p in enumerate(periods[:-1]) if p.accrual_end == call_date),
                None,
            )
            if cut is None:
                raise InvalidTermSheet(
                    f"redeem_at: date {call_date} is not a coupon accrual_end date before maturity"
                )
            last_p = periods[cut]
            redeemed_principal = last_p.principal + (
                (last_p.notional - last_p.principal) * call_price / Decimal(100)
            )
            periods = (
                *periods[:cut],
                dataclasses.replace(last_p, principal=redeemed_principal),
            )
        final_payment = periods[-1].payment_date

        if not (term.issue_date <= settle < final_payment):
            raise SettlementOutOfRange(
                f"Settlement date {settle} is out of range "
                f"[{term.issue_date}, {final_payment})"
            )

        c = next(
            (i for i, p in enumerate(periods) if p.accrual_start <= settle < p.accrual_end),
            None,
        )
        if c is None:
            raise SettlementOutOfRange(
                f"Settlement date {settle} is on or after maturity date {term.maturity_date} "
                f"(issue={term.issue_date}, final_payment={final_payment})"
            )

        cur = periods[c]
        start_c, end_c = cur.accrual_start, cur.accrual_end

        denom_accrued = year_fraction(
            term.day_count,
            start_c,
            end_c,
            period_start=start_c,
            period_end=end_c,
            frequency=term.frequency,
        )
        if denom_accrued == 0:
            frac = Decimal(0)
        else:
            num_accrued = year_fraction(
                term.day_count,
                start_c,
                settle,
                period_start=start_c,
                period_end=end_c,
                frequency=term.frequency,
            )
            frac = num_accrued / denom_accrued
        accrued = cur.coupon * frac

        record_date = cur.payment_date - timedelta(days=term.ex_coupon_days)
        is_ex_coupon = settle >= record_date
        if is_ex_coupon:
            if c == len(periods) - 1:
                raise SettlementOutOfRange(
                    f"Settlement date {settle} is in the final period's ex-coupon window "
                    f"(record_date={record_date})"
                )
            accrued = accrued - cur.coupon

        amounts: list[Decimal] = []
        exponents: list[Decimal] = []
        payment_dates: list[date] = []

        if term.yield_convention == YieldConvention.STREET:
            base = term.frequency
            ref_start_c = cur.ref_start
            denom_w = year_fraction(
                term.day_count,
                ref_start_c,
                end_c,
                period_start=ref_start_c,
                period_end=end_c,
                frequency=term.frequency,
            )
            if denom_w == 0:
                w = Decimal(0)
            else:
                yf_period = year_fraction(
                    term.day_count,
                    start_c,
                    end_c,
                    period_start=ref_start_c,
                    period_end=end_c,
                    frequency=term.frequency,
                )
                yf_accrued = year_fraction(
                    term.day_count,
                    start_c,
                    settle,
                    period_start=ref_start_c,
                    period_end=end_c,
                    frequency=term.frequency,
                )
                w = (yf_period - yf_accrued) / denom_w

            for i in range(c, len(periods)):
                p = periods[i]
                if i == c and is_ex_coupon:
                    continue
                amount = p.coupon + p.principal
                amounts.append(amount)
                exponents.append(Decimal(i - c) + w)
                payment_dates.append(p.payment_date)
        elif term.yield_convention == YieldConvention.XIRR:
            base = 1
            for i in range(c, len(periods)):
                p = periods[i]
                if i == c and is_ex_coupon:
                    continue
                amount = p.coupon + p.principal
                amounts.append(amount)
                exponents.append(Decimal((p.payment_date - settle).days) / Decimal(365))
                payment_dates.append(p.payment_date)
        else:
            raise UnsupportedConvention(
                f"Unsupported yield convention: {term.yield_convention!r}"
            )

        return Projection(
            bond_id=term.bond_id,
            settlement_date=settle,
            amounts=tuple(amounts),
            exponents=tuple(exponents),
            payment_dates=tuple(payment_dates),
            base=base,
            accrued=accrued,
        )
