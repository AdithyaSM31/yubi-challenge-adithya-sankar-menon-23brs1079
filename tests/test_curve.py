import csv
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from hypothesis import given, strategies as st

from bondengine.calendar import WEEKEND_ONLY
from bondengine.domain import DayCount, YieldConvention
from bondengine.errors import SpreadNotFound
from bondengine.pricing.curve import Z_MAX, Z_MIN, ZeroCurve, price_from_curve, solve_z_spread
from bondengine.pricing.reference import dirty_price, price_from_yield
from bondengine.projection import project
from conftest import make
from helpers import close
from strategies import settled_bonds

SAMPLE_CURVE = Path(__file__).resolve().parents[1] / "data" / "sample" / "curve.csv"
TWO = ZeroCurve(((Decimal(1), Decimal("0.06")), (Decimal(2), Decimal("0.07"))))
UPWARD = ZeroCurve(((Decimal("0.5"), Decimal("0.065")), (Decimal(10), Decimal("0.072"))))


def _xirr_bond():
    return make(date(2024, 1, 1), date(2031, 1, 1), 1, c="0.09", dc=DayCount.ACT_ACT_SEBI, yc=YieldConvention.XIRR)


def test_interpolation_is_linear_in_rate_times_time():
    # r·t: 0.06 at t=1, 0.14 at t=2 → 0.10 at t=1.5
    assert close(TWO.zero_rate(Decimal("1.5")), Decimal("0.10") / Decimal("1.5"))
    assert close(TWO.zero_rate(Decimal("1.25")) * Decimal("1.25"), Decimal("0.08"))


def test_pillars_exact_and_flat_extrapolation():
    assert TWO.zero_rate(Decimal(1)) == Decimal("0.06") and TWO.zero_rate(Decimal(2)) == Decimal("0.07")
    assert TWO.zero_rate(Decimal("0.5")) == Decimal("0.06") and TWO.zero_rate(Decimal(0)) == Decimal("0.06")
    assert TWO.zero_rate(Decimal(50)) == Decimal("0.07")


def test_discount_is_exp_minus_rt():
    assert TWO.discount(Decimal(0)) == 1
    assert close(TWO.discount(Decimal("1.5")), Decimal("-0.10").exp())
    assert close(TWO.discount(Decimal(3)), Decimal("-0.21").exp())


def test_forward_rates_are_piecewise_flat():
    # log-linear discount factors ⇔ constant instantaneous forward between pillars (here 0.08)
    a, b, c = (TWO.discount(Decimal(x)) for x in ("1.2", "1.5", "1.8"))
    assert close((a / b).ln() / Decimal("0.3"), Decimal("0.08"), Decimal("1e-28"))
    assert close((b / c).ln() / Decimal("0.3"), Decimal("0.08"), Decimal("1e-28"))


@pytest.mark.parametrize("pillars", [
    (),
    ((Decimal(2), Decimal("0.07")), (Decimal(1), Decimal("0.06"))),     # decreasing
    ((Decimal(1), Decimal("0.06")), (Decimal(1), Decimal("0.07"))),     # duplicate t
    ((Decimal(0), Decimal("0.06")),),                                   # t = 0
    ((Decimal(-1), Decimal("0.06")),),                                  # t < 0
    ((Decimal(1), 0.06),),                                              # float rate
    ((1, Decimal("0.06")),),                                            # int time
    ((Decimal(1), Decimal("NaN")),),
    ((Decimal("Infinity"), Decimal("0.06")),),
    ((Decimal(1),),),                                                   # not a pair
    [(Decimal(1), Decimal("0.06"))],                                    # list, not tuple
])
def test_invalid_curve_rejected(pillars):
    with pytest.raises(ValueError):
        ZeroCurve(pillars)


@pytest.mark.parametrize("t", [Decimal(-1), Decimal("NaN"), 1.5])
def test_bad_time_rejected(t):
    with pytest.raises(ValueError):
        TWO.zero_rate(t)


def test_flat_curve_equals_xirr_yield():
    t, s = _xirr_bond(), date(2025, 5, 20)
    flat = ZeroCurve(((Decimal(1), Decimal("1.07").ln()),))
    assert abs(price_from_curve(t, s, flat, WEEKEND_ONLY) - dirty_price(project(t, s, WEEKEND_ONLY), Decimal("0.07"))) < Decimal("1e-25")


def test_z_spread_over_flat_curve_at_the_yield_is_zero():
    t, s = _xirr_bond(), date(2025, 5, 20)
    flat = ZeroCurve(((Decimal(1), Decimal("1.07").ln()),))
    clean = price_from_yield(t, s, Decimal("0.07"), WEEKEND_ONLY).clean_price
    assert abs(solve_z_spread(t, s, clean, flat, WEEKEND_ONLY)) < Decimal("1e-25")


def test_z_spread_is_a_parallel_shift():
    t, s = _xirr_bond(), date(2025, 5, 20)
    z = Decimal("0.0125")
    shifted = ZeroCurve(tuple((p, r + z) for p, r in UPWARD.pillars))
    assert close(price_from_curve(t, s, UPWARD, WEEKEND_ONLY, z), price_from_curve(t, s, shifted, WEEKEND_ONLY), Decimal("1e-28"))


@given(settled_bonds(), st.decimals(min_value=Decimal("-0.01"), max_value=Decimal("0.05"), places=4))
def test_z_spread_round_trip(bond, z):
    t, s = bond
    clean = price_from_curve(t, s, UPWARD, WEEKEND_ONLY, z) - project(t, s, WEEKEND_ONLY).accrued
    assert abs(solve_z_spread(t, s, clean, UPWARD, WEEKEND_ONLY) - z) < Decimal("1e-20")


@given(settled_bonds(), st.decimals(min_value=Decimal("-0.01"), max_value=Decimal("0.05"), places=4),
       st.decimals(min_value=Decimal("0.0001"), max_value=Decimal("0.01"), places=4))
def test_price_strictly_decreasing_in_spread(bond, z, dz):
    t, s = bond
    assert price_from_curve(t, s, UPWARD, WEEKEND_ONLY, z) > price_from_curve(t, s, UPWARD, WEEKEND_ONLY, z + dz)


def test_unreachable_and_bad_prices_raise():
    t, s = _xirr_bond(), date(2025, 5, 20)
    acc = project(t, s, WEEKEND_ONLY).accrued
    top = price_from_curve(t, s, UPWARD, WEEKEND_ONLY, Z_MIN) - acc
    bottom = price_from_curve(t, s, UPWARD, WEEKEND_ONLY, Z_MAX) - acc
    for clean in (top * 2, bottom / 2, Decimal(0), Decimal(-5), Decimal("NaN"), Decimal("Infinity"), 101.5):
        with pytest.raises(SpreadNotFound):
            solve_z_spread(t, s, clean, UPWARD, WEEKEND_ONLY)


def test_domain_edges_solve_exactly():
    t = _xirr_bond()
    s = t.issue_date        # accrued = 0, so clean stays > 0 even at Z_MAX
    assert project(t, s, WEEKEND_ONLY).accrued == 0
    for edge in (Z_MIN, Z_MAX):
        clean = price_from_curve(t, s, UPWARD, WEEKEND_ONLY, edge)
        assert solve_z_spread(t, s, clean, UPWARD, WEEKEND_ONLY) == edge


def test_sample_curve_file_is_valid():
    with SAMPLE_CURVE.open(newline="", encoding="utf-8-sig") as fh:
        rows = list(csv.DictReader(fh))
    curve = ZeroCurve(tuple((Decimal(r["t_years"]), Decimal(r["zero_rate"])) for r in rows))
    assert len(curve.pillars) >= 5 and curve.pillars[-1][0] >= 30
    assert all(Decimal("0") < r < Decimal("0.15") for _, r in curve.pillars)
