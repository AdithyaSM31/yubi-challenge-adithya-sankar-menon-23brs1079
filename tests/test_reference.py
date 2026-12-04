import dataclasses
from datetime import date
from decimal import Decimal

import pytest
from hypothesis import given, settings

from bondengine.calendar import WEEKEND_ONLY
from bondengine.domain import DayCount, YieldConvention
from bondengine.errors import YieldNotFound
from bondengine.precision import engine_context
from bondengine.pricing.reference import (
    Y_MAX,
    Y_MIN,
    _discount_factors,
    dirty_price,
    dirty_price_derivative,
    price_from_clean,
    price_from_yield,
    risk_measures,
    solve_yield,
)
from bondengine.projection import project
from conftest import make
from helpers import D, close
from strategies import settled_bonds, term_sheets, yields

ICMA = DayCount.ACT_ACT_ICMA


# ---- textbook values ---------------------------------------------------------
def test_par_bond_on_coupon_date_prices_at_100(gs2033):
    r = price_from_yield(gs2033, date(2023, 7, 24), Decimal("0.0718"), WEEKEND_ONLY)
    assert abs(r.clean_price - 100) < Decimal("1e-25") and r.accrued == 0


def test_zero_coupon_closed_form():
    t = make(date(2024, 1, 1), date(2026, 1, 1), 2, c="0", dc=ICMA)
    r = price_from_yield(t, date(2024, 1, 1), Decimal("0.08"), WEEKEND_ONLY)
    assert abs(r.dirty_price - Decimal("85.4804191")) < Decimal("1e-6")


def test_risk_two_year_annual_par_bond():
    t = make(date(2024, 1, 1), date(2026, 1, 1), 1, c="0.10", dc=ICMA)
    k = price_from_yield(t, date(2024, 1, 1), Decimal("0.10"), WEEKEND_ONLY).risk
    tol = Decimal("1e-7")
    assert abs(k.macaulay_duration - Decimal("1.9090909")) < tol
    assert abs(k.modified_duration - Decimal("1.7355372")) < tol
    assert abs(k.convexity - Decimal("4.6581518")) < tol            # = 6200/1331
    assert abs(k.dv01 - Decimal("0.017355372")) < tol
    assert abs(k.price_yield_elasticity - Decimal("-0.17355372")) < tol


def test_xirr_discounts_actual_days_to_payment():
    t = make(date(2024, 1, 1), date(2025, 1, 1), 1, c="0.10", dc=DayCount.ACT_ACT_SEBI,
             yc=YieldConvention.XIRR)
    r = price_from_yield(t, date(2024, 1, 1), Decimal("0.10"), WEEKEND_ONLY)
    with engine_context():
        expected = Decimal(110) / Decimal("1.1") ** D(366, 365)    # 2024 is leap: 366 days
    assert close(r.dirty_price, expected, Decimal("1e-28"))


# ---- solver ------------------------------------------------------------------
def test_clean_price_round_trip(gs2033):
    r = price_from_clean(gs2033, date(2023, 7, 24), Decimal("100"), WEEKEND_ONLY)
    assert abs(r.yield_ - Decimal("0.0718")) < Decimal("1e-25")


@pytest.mark.parametrize("y", ["-0.05", "0", "0.0001", "0.25", "4"])
def test_round_trip_across_the_domain(gs2033, y):
    settle = date(2026, 2, 11)
    clean = price_from_yield(gs2033, settle, Decimal(y), WEEKEND_ONLY).clean_price
    assert abs(price_from_clean(gs2033, settle, clean, WEEKEND_ONLY).yield_ - Decimal(y)) < Decimal("1e-20")


@pytest.mark.parametrize("clean", ["0", "-5", "1000000"])
def test_unreachable_price_raises(gs2033, clean):           # Review Focus 2
    with pytest.raises(YieldNotFound):
        price_from_clean(gs2033, date(2024, 4, 24), Decimal(clean), WEEKEND_ONLY)


@pytest.mark.parametrize("y", ["-0.2", "5.5", "NaN", "Infinity"])
def test_yield_outside_domain_raises(gs2033, y):
    with pytest.raises(YieldNotFound):
        price_from_yield(gs2033, date(2024, 4, 24), Decimal(y), WEEKEND_ONLY)


def test_bounds_are_reachable_exactly(gs2033):
    p = project(gs2033, date(2024, 4, 24), WEEKEND_ONLY)
    assert solve_yield(p, dirty_price(p, Y_MIN)) == Y_MIN
    assert solve_yield(p, dirty_price(p, Y_MAX)) == Y_MAX


# ---- calculus consistency ----------------------------------------------------
def test_derivative_matches_central_difference(gs2033):
    p = project(gs2033, date(2025, 5, 13), WEEKEND_ONLY)
    y, h = Decimal("0.0731"), Decimal("1e-12")
    with engine_context():
        fd = (dirty_price(p, y + h) - dirty_price(p, y - h)) / (2 * h)
    assert close(dirty_price_derivative(p, y), fd, Decimal("1e-12"))


def test_modified_duration_is_minus_dp_over_p(gs2033):
    settle, y = date(2025, 5, 13), Decimal("0.0731")
    r = price_from_yield(gs2033, settle, y, WEEKEND_ONLY)
    p = project(gs2033, settle, WEEKEND_ONLY)
    with engine_context():
        expected = -dirty_price_derivative(p, y) / r.dirty_price
    assert close(r.risk.modified_duration, expected, Decimal("1e-28"))


# ---- odd shapes --------------------------------------------------------------
def test_one_day_30_360_stub_prices():
    t = make(date(2024, 1, 30), date(2025, 1, 31), 12, dc=DayCount.THIRTY_360_BOND, eom=True)
    r = price_from_yield(t, date(2024, 1, 30), Decimal("0.07"), WEEKEND_ONLY)
    assert r.dirty_price > 0


def test_clean_is_exactly_what_was_quoted(gs2033):
    r = price_from_clean(gs2033, date(2024, 4, 24), Decimal("98.7654"), WEEKEND_ONLY)
    assert r.clean_price == Decimal("98.7654") and r.dirty_price == r.clean_price + r.accrued


@pytest.mark.parametrize("bad", [Decimal("NaN"), Decimal("Infinity"), Decimal("-Infinity"), 0.07])
def test_non_finite_or_non_decimal_direct_calls_raise(gs2033, bad):
    p = project(gs2033, date(2024, 4, 24), WEEKEND_ONLY)
    with pytest.raises(YieldNotFound):
        dirty_price(p, bad)  # type: ignore[arg-type]
    with pytest.raises(YieldNotFound):
        dirty_price_derivative(p, bad)  # type: ignore[arg-type]
    with pytest.raises(YieldNotFound):
        risk_measures(p, bad)  # type: ignore[arg-type]
    with pytest.raises(YieldNotFound):
        solve_yield(p, bad)  # type: ignore[arg-type]


def test_fast_discounting_matches_naive_definition():
    with engine_context():
        assert _discount_factors((), Decimal("1.05")) == []

        # STREET-like 30y monthly with fractional w = 1/3
        w = Decimal(1) / Decimal(3)
        street_exps = tuple(Decimal(i) + w for i in range(360))
        for factor in (Decimal("0.9"), Decimal("1"), Decimal("1.005"), Decimal("6")):
            fast = _discount_factors(street_exps, factor)
            naive = [factor ** (-e) for e in street_exps]
            assert len(fast) == len(naive)
            for a, b in zip(fast, naive):
                assert abs(a - b) <= Decimal("1e-28") * max(Decimal(1), abs(b))

        # XIRR-like non-unit spacing and e0 == 0
        xirr_exps = (Decimal("0"), Decimal("0.5"), Decimal("1.0"), Decimal("1.50136986"), Decimal("2.50136986"))
        factor = Decimal("1.08")
        fast_xirr = _discount_factors(xirr_exps, factor)
        naive_xirr = [factor ** (-e) for e in xirr_exps]
        for a, b in zip(fast_xirr, naive_xirr):
            assert close(a, b, Decimal("1e-28"))


def test_price_insensitive_to_yield_raises_on_solve():
    # Final period 30 Nov → 31 Dec 2025 under 30/360 Bond Basis; settle 30 Dec: E − A = 30 − 30 = 0.
    t = make(date(2025, 1, 31), date(2025, 12, 31), 12, dc=DayCount.THIRTY_360_BOND, eom=True)
    p = project(t, date(2025, 12, 30), WEEKEND_ONLY)
    assert p.exponents == (Decimal(0),)
    with pytest.raises(YieldNotFound):
        solve_yield(p, p.amounts[0])
    r = price_from_yield(t, date(2025, 12, 30), Decimal("0.07"), WEEKEND_ONLY)
    assert close(r.clean_price, Decimal(100))         # accrued = full coupon, so clean = par


@settings(max_examples=50)
@given(settled_bonds(term_sheets().map(lambda t: dataclasses.replace(t, yield_convention=YieldConvention.XIRR))), yields())
def test_xirr_discounting_matches_full_powers(bond, y):
    t, s = bond
    p = project(t, s, WEEKEND_ONLY)
    naive = sum((a * (1 + y) ** (-e) for a, e in zip(p.amounts, p.exponents)), Decimal(0))
    assert abs(dirty_price(p, y) - naive) <= Decimal("1e-28") * naive
