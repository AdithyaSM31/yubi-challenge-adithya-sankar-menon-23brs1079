import dataclasses
from datetime import date
from decimal import Decimal

import pytest
from hypothesis import assume, given, strategies as st

from bondengine.calendar import WEEKEND_ONLY
from bondengine.errors import InvalidTermSheet, YieldNotFound
from bondengine.pricing.reference import dirty_price, price_from_clean, price_from_yield
from bondengine.pricing.workout import yield_to_worst, yields_to_workout
from bondengine.projection import project
from bondengine.schedule import generate_schedule
from conftest import make
from helpers import sensitive
from strategies import settled_bonds

D = Decimal
CALLS = ((date(2028, 7, 24), D("101")), (date(2030, 7, 24), D("100.5")))


@pytest.fixture
def callable2033(gs2033):
    return dataclasses.replace(gs2033, call_schedule=CALLS)


def test_call_date_off_the_coupon_grid_is_rejected(gs2033):
    t = dataclasses.replace(gs2033, call_schedule=((date(2028, 7, 25), D("101")),))
    with pytest.raises(InvalidTermSheet, match="call_schedule"):
        generate_schedule(t, WEEKEND_ONLY)


def test_redeem_at_truncates_and_pays_the_call_price(gs2033):
    s = date(2026, 12, 4)
    full = project(gs2033, s, WEEKEND_ONLY)
    called = project(gs2033, s, WEEKEND_ONLY, redeem_at=(date(2028, 7, 24), D("102")))
    n = len(called.amounts)
    assert n == 4 and called.payment_dates[-1] == date(2028, 7, 24)
    assert called.payment_dates == full.payment_dates[:n]
    assert called.exponents == full.exponents[:n]
    assert called.amounts[:-1] == full.amounts[:n - 1]
    assert called.amounts[-1] == full.amounts[n - 1] + D("102")
    assert called.accrued == full.accrued and called.base == full.base


def test_redeem_at_scales_the_call_price_by_outstanding_principal():
    t = make(date(2024, 1, 15), date(2030, 1, 15), 2, amortization=[(date(2026, 1, 15), D("30"))])
    called = project(t, date(2026, 12, 4), WEEKEND_ONLY, redeem_at=(date(2028, 1, 15), D("101")))
    assert called.amounts[-1] == D("70") * D("0.07") / 2 + D("70.70")


@pytest.mark.parametrize("when", [date(2033, 7, 24), date(2028, 7, 25)])
def test_redeem_at_must_be_a_coupon_date_before_maturity(gs2033, when):
    with pytest.raises(InvalidTermSheet, match="redeem_at"):
        project(gs2033, date(2026, 12, 4), WEEKEND_ONLY, redeem_at=(when, D("100")))


def test_par_bond_called_at_par_yields_its_coupon(gs2033):
    t = dataclasses.replace(gs2033, call_schedule=((date(2028, 7, 24), D("100")),))
    ws = yields_to_workout(t, date(2026, 7, 24), D("100"), WEEKEND_ONLY)
    assert [w.workout_date for w in ws] == [date(2028, 7, 24), date(2033, 7, 24)]
    assert all(abs(w.yield_ - D("0.0718")) < D("1e-25") for w in ws)


@pytest.mark.parametrize("clean, workout", [
    ("104", date(2028, 7, 24)),   # deep premium: the first call is worst
    ("101", date(2030, 7, 24)),   # small premium: the cheaper second call is worst
    ("99", date(2033, 7, 24)),    # discount: holding to maturity is worst
])
def test_yield_to_worst_picks_the_lowest_workout(callable2033, clean, workout):
    w = yield_to_worst(callable2033, date(2026, 12, 4), D(clean), WEEKEND_ONLY)
    ws = yields_to_workout(callable2033, date(2026, 12, 4), D(clean), WEEKEND_ONLY)
    assert w.workout_date == workout and w == min(ws, key=lambda x: x.yield_)


def test_ytw_without_calls_is_the_ytm(gs2033):
    s, clean = date(2026, 12, 4), D("98.50")
    (w,) = yields_to_workout(gs2033, s, clean, WEEKEND_ONLY)
    assert w.workout_date == gs2033.maturity_date and w.redemption_price == 100
    assert w.yield_ == price_from_clean(gs2033, s, clean, WEEKEND_ONLY).yield_


def test_calls_already_passed_are_skipped(callable2033):
    ws = yields_to_workout(callable2033, date(2029, 1, 10), D("100"), WEEKEND_ONLY)
    assert [w.workout_date for w in ws] == [date(2030, 7, 24), date(2033, 7, 24)]


def test_call_inside_its_ex_coupon_window_is_skipped(callable2033):
    t = dataclasses.replace(callable2033, ex_coupon_days=10)
    ws = yields_to_workout(t, date(2028, 7, 20), D("100"), WEEKEND_ONLY)
    assert date(2028, 7, 24) not in [w.workout_date for w in ws]


def test_call_yield_below_y_min_raises_and_names_the_call(callable2033):
    with pytest.raises(YieldNotFound, match="call 2028-07-24"):
        yield_to_worst(callable2033, date(2028, 7, 3), D("130"), WEEKEND_ONLY)


def test_call_yield_above_y_max_is_left_out(callable2033):
    ws = yields_to_workout(callable2033, date(2028, 7, 3), D("30"), WEEKEND_ONLY)
    assert [w.workout_date for w in ws] == [date(2030, 7, 24), date(2033, 7, 24)]


@st.composite
def callable_settled(draw):
    t, s = draw(settled_bonds())
    ends = [p.accrual_end for p in generate_schedule(t, WEEKEND_ONLY)[:-1]]
    assume(ends)
    picks = draw(st.lists(st.sampled_from(ends), min_size=1, max_size=3, unique=True))
    prices = st.decimals(min_value=D("100"), max_value=D("105"), places=2)
    return dataclasses.replace(t, call_schedule=tuple((d, draw(prices)) for d in sorted(picks))), s


@given(callable_settled(), st.decimals(min_value=D("0.0001"), max_value=D("0.15"), places=6))
def test_yield_to_worst_invariants(bond, y):
    t, s = bond
    assume(sensitive(project(t, s, WEEKEND_ONLY)))
    clean = price_from_yield(t, s, y, WEEKEND_ONLY).clean_price
    try:
        ws = yields_to_workout(t, s, clean, WEEKEND_ONLY)
    except YieldNotFound:
        assume(False)
    *calls, to_maturity = ws
    assert to_maturity.workout_date == t.maturity_date and abs(to_maturity.yield_ - y) < D("1e-20")
    assert [w.workout_date for w in calls] == sorted(w.workout_date for w in calls)
    assert {w.workout_date for w in calls} <= {d for d, _ in t.call_schedule}
    worst = yield_to_worst(t, s, clean, WEEKEND_ONLY)
    assert worst.yield_ == min(w.yield_ for w in ws) and worst.yield_ <= y + D("1e-20")
    for w in calls:   # each call yield reprices the bond redeemed on that call date
        proj = project(t, s, WEEKEND_ONLY, redeem_at=(w.workout_date, w.redemption_price))
        assert abs(dirty_price(proj, w.yield_) - (clean + proj.accrued)) < D("1e-20")
