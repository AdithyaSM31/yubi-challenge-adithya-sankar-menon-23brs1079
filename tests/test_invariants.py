from datetime import timedelta
from decimal import Decimal

from hypothesis import assume, given

from bondengine.calendar import WEEKEND_ONLY
from bondengine.pricing.reference import dirty_price, price_from_yield, solve_yield
from bondengine.projection import project
from bondengine.schedule import generate_schedule
from helpers import close
from strategies import regular_bonds, settled_bonds, term_sheets, yields


def _sensitive(p):
    return any(a > 0 and e > 0 for a, e in zip(p.amounts, p.exponents))


@given(settled_bonds(), yields())
def test_yield_price_round_trip(bond, y):
    t, s = bond
    p = project(t, s, WEEKEND_ONLY)
    assume(_sensitive(p))
    assert abs(solve_yield(p, dirty_price(p, y)) - y) < Decimal("1e-20")


@given(settled_bonds(), yields(), yields())
def test_price_strictly_decreasing_in_yield(bond, y1, y2):
    assume(y1 != y2)
    y1, y2 = sorted((y1, y2))
    t, s = bond
    p = project(t, s, WEEKEND_ONLY)
    assume(_sensitive(p))
    assert dirty_price(p, y1) > dirty_price(p, y2)


@given(settled_bonds(), yields())
def test_clean_plus_accrued_equals_dirty(bond, y):
    t, s = bond
    r = price_from_yield(t, s, y, WEEKEND_ONLY)
    assert close(r.clean_price + r.accrued, r.dirty_price)


@given(settled_bonds())
def test_accrued_bounds(bond):
    t, s = bond
    cur = next(p for p in generate_schedule(t, WEEKEND_ONLY) if p.accrual_start <= s < p.accrual_end)
    acc = project(t, s, WEEKEND_ONLY).accrued
    if s >= cur.payment_date - timedelta(days=t.ex_coupon_days):
        assert -cur.coupon <= acc <= 0                  # ex-coupon: buyer gives back the unearned part
    else:
        assert 0 <= acc <= cur.coupon


@given(settled_bonds(), yields())
def test_risk_signs_and_duration_bounds(bond, y):
    t, s = bond
    p = project(t, s, WEEKEND_ONLY)
    assume(_sensitive(p))
    k = price_from_yield(t, s, y, WEEKEND_ONLY).risk
    times = [e / p.base for a, e in zip(p.amounts, p.exponents) if a > 0]
    assert k.convexity > 0 and k.modified_duration > 0
    assert min(times) - Decimal("1e-28") <= k.macaulay_duration <= max(times) + Decimal("1e-28")


@given(term_sheets())
def test_schedule_contiguous_complete_and_conserves_principal(t):
    s = generate_schedule(t, WEEKEND_ONLY)
    assert s[0].accrual_start == t.issue_date and s[-1].accrual_end == t.maturity_date
    assert all(a.accrual_end == b.accrual_start for a, b in zip(s, s[1:]))
    assert all(WEEKEND_ONLY.is_business_day(p.payment_date) for p in s)
    assert sum(p.principal for p in s) == 100
    assert all(b.notional == a.notional - a.principal for a, b in zip(s, s[1:]))
    assert all(p.coupon >= 0 for p in s)


@given(settled_bonds(), yields())
def test_deterministic(bond, y):
    t, s = bond
    assert price_from_yield(t, s, y, WEEKEND_ONLY) == price_from_yield(t, s, y, WEEKEND_ONLY)


@given(regular_bonds())
def test_coupon_equals_yield_prices_at_par_on_issue(t):
    r = price_from_yield(t, t.issue_date, t.coupon_rate, WEEKEND_ONLY)
    assert abs(r.clean_price - 100) < Decimal("1e-25")
