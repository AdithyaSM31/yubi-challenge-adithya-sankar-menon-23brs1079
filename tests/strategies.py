import dataclasses
from datetime import date, timedelta
from decimal import Decimal

from hypothesis import assume, strategies as st

from bondengine.calendar import WEEKEND_ONLY
from bondengine.domain import DayCount, TermSheet, YieldConvention
from bondengine.schedule import add_months, generate_schedule

FREQS = [1, 2, 4, 12]


@st.composite
def term_sheets(draw):
    """Any valid term sheet: every day count, frequency, both yield conventions, EOM, ex-coupon, amortization."""
    t = TermSheet(
        bond_id="H",
        issue_date=(issue := draw(st.dates(date(2015, 1, 1), date(2030, 12, 31)))),
        maturity_date=issue + timedelta(days=draw(st.integers(60, 30 * 365))),
        coupon_rate=draw(st.decimals(min_value=Decimal("0"), max_value=Decimal("0.15"), places=4)),
        frequency=draw(st.sampled_from(FREQS)),
        day_count=draw(st.sampled_from(list(DayCount))),
        yield_convention=draw(st.sampled_from(list(YieldConvention))),
        end_of_month=draw(st.booleans()),
        ex_coupon_days=draw(st.sampled_from([0, 1, 15])),
    )
    if draw(st.booleans()):
        periods = generate_schedule(t, WEEKEND_ONLY)
        if len(periods) >= 3:
            d = draw(st.sampled_from([p.accrual_end for p in periods[:-1]]))
            amt = draw(st.decimals(min_value=Decimal("1"), max_value=Decimal("50"), places=2))
            t = dataclasses.replace(t, amortization=((d, amt),))
    return t


@st.composite
def settled_bonds(draw, terms=None):
    """(term, settle) with settle anywhere it is legal: [issue, final payment − ex_coupon_days)."""
    t = draw(terms if terms is not None else term_sheets())
    last = generate_schedule(t, WEEKEND_ONLY)[-1]
    upper = last.payment_date - timedelta(days=t.ex_coupon_days) - timedelta(days=1)
    assume(upper >= t.issue_date)
    return t, draw(st.dates(t.issue_date, upper))


def yields():
    return st.decimals(min_value=Decimal("-0.02"), max_value=Decimal("0.40"), places=6)


def positive_yields():
    return st.decimals(min_value=Decimal("0.0001"), max_value=Decimal("0.40"), places=6)


@st.composite
def regular_bonds(draw):
    """Bonds QuantLib prices by the same convention: ICMA or 30/360, regular periods, day ≤ 28, no EOM/ex/amortization."""
    f = draw(st.sampled_from(FREQS))
    m = draw(st.dates(date(2016, 1, 1), date(2055, 12, 28)))
    maturity = m.replace(day=min(m.day, 28))
    n = draw(st.integers(1, 120 if f == 12 else 30 * f))
    return TermSheet(
        bond_id="Q",
        issue_date=add_months(maturity, -n * (12 // f), False),
        maturity_date=maturity,
        coupon_rate=draw(st.decimals(min_value=Decimal("0"), max_value=Decimal("0.15"), places=4)),
        frequency=f,
        day_count=draw(st.sampled_from([DayCount.ACT_ACT_ICMA, DayCount.THIRTY_360_BOND])),
        end_of_month=False,
    )
