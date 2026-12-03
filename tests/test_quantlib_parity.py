from datetime import timedelta
from decimal import Decimal

import QuantLib as ql
from hypothesis import given, strategies as st

from bondengine.calendar import WEEKEND_ONLY
from bondengine.domain import DayCount
from bondengine.pricing.reference import price_from_yield
from bondengine.schedule import generate_schedule
from strategies import positive_yields, regular_bonds

FREQ = {1: ql.Annual, 2: ql.Semiannual, 4: ql.Quarterly, 12: ql.Monthly}


def qd(d):
    return ql.Date(d.day, d.month, d.year)


@st.composite
def regular_settled(draw):
    t = draw(regular_bonds())
    last_payment = generate_schedule(t, WEEKEND_ONLY)[-1].payment_date
    return t, draw(st.dates(t.issue_date, last_payment - timedelta(days=1)))


def ql_bond(t, settle):
    ql.Settings.instance().evaluationDate = qd(settle)
    sch = ql.Schedule(qd(t.issue_date), qd(t.maturity_date), ql.Period(FREQ[t.frequency]),
                      ql.NullCalendar(), ql.Unadjusted, ql.Unadjusted, ql.DateGeneration.Backward, False)
    dc = (ql.ActualActual(ql.ActualActual.ISMA, sch) if t.day_count == DayCount.ACT_ACT_ICMA
          else ql.Thirty360(ql.Thirty360.BondBasis))
    return ql.FixedRateBond(0, 100.0, sch, [float(t.coupon_rate)], dc, ql.Unadjusted), dc


@given(regular_settled(), positive_yields())
def test_price_accrued_and_risk_match_quantlib(bond, y):
    t, s = bond
    ours = price_from_yield(t, s, y, WEEKEND_ONLY)
    qb, dc = ql_bond(t, s)
    rate = ql.InterestRate(float(y), dc, ql.Compounded, FREQ[t.frequency])
    assert abs(float(ours.clean_price) - ql.BondFunctions.cleanPrice(qb, rate, qd(s))) < 1e-8
    assert abs(float(ours.accrued) - qb.accruedAmount(qd(s))) < 1e-10
    assert abs(float(ours.risk.modified_duration)
               - ql.BondFunctions.duration(qb, rate, ql.Duration.Modified, qd(s))) < 1e-8
    assert abs(float(ours.risk.convexity) - ql.BondFunctions.convexity(qb, rate, qd(s))) < 1e-6


@given(regular_settled(), positive_yields())
def test_yield_from_price_matches_quantlib(bond, y):
    t, s = bond
    clean = price_from_yield(t, s, y, WEEKEND_ONLY).clean_price
    qb, dc = ql_bond(t, s)
    qy = ql.BondFunctions.bondYield(qb, ql.BondPrice(float(clean), ql.BondPrice.Clean), dc,
                                    ql.Compounded, FREQ[t.frequency], qd(s), 1e-14, 200)
    assert abs(qy - float(y)) < 1e-10
