from datetime import date
from decimal import Decimal

from bondengine.calendar import WEEKEND_ONLY
from bondengine.domain import DayCount, YieldConvention
from bondengine.projection import project
from bondengine.synth import generate_term_sheets
from bondengine.validation import validate_term_sheet

AS_OF = date(2026, 12, 4)


def test_same_seed_same_portfolio_different_seed_different():
    a, b, c = (generate_term_sheets(300, s, AS_OF) for s in (7, 7, 8))
    assert len(a) == 300 and a == b and a != c


def test_every_synthetic_bond_is_valid_and_priceable_at_as_of():
    for t in generate_term_sheets(500, 7, AS_OF):
        validate_term_sheet(t)
        assert t.issue_date <= AS_OF < t.maturity_date
        assert project(t, AS_OF, WEEKEND_ONLY).amounts


def test_portfolio_mixes_every_convention():
    ts = generate_term_sheets(500, 7, AS_OF)
    assert {t.day_count for t in ts} == set(DayCount)
    assert {t.frequency for t in ts} == {1, 2, 4, 12}
    assert {t.yield_convention for t in ts} == set(YieldConvention)
    assert {t.end_of_month for t in ts} == {True, False}
    assert {t.ex_coupon_days for t in ts} == {0, 15}
    assert len({t.bond_id for t in ts}) == 500
    assert all(t.coupon_rate == t.coupon_rate.quantize(Decimal("0.0001")) for t in ts)


def test_zero_bonds():
    assert generate_term_sheets(0, 7, AS_OF) == []
