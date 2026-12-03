from datetime import date, timedelta
from decimal import Decimal

import pytest
from hypothesis import given, strategies as st

from bondengine.daycount import day_count_days, year_fraction
from bondengine.domain import DayCount
from helpers import D, close

ICMA, SEBI, ISDA = DayCount.ACT_ACT_ICMA, DayCount.ACT_ACT_SEBI, DayCount.ACT_ACT_ISDA
BOND, E360 = DayCount.THIRTY_360_BOND, DayCount.THIRTY_E_360


# ---- simple actual-day conventions ----------------------------------------
def test_act_365f():
    assert year_fraction(DayCount.ACT_365F, date(2024, 1, 1), date(2024, 7, 1)) == D(182, 365)

def test_act_360():
    assert year_fraction(DayCount.ACT_360, date(2024, 1, 1), date(2024, 7, 1)) == D(182, 360)

def test_actual_days_counted():
    assert day_count_days(DayCount.ACT_365F, date(2024, 2, 29), date(2024, 8, 31)) == 184


# ---- ACT/ACT ISDA: split by calendar year ---------------------------------
def test_isda_spans_two_years():
    yf = year_fraction(ISDA, date(2023, 11, 1), date(2024, 3, 1))
    assert close(yf, D(61, 365) + D(60, 366))

def test_isda_full_leap_year_is_exactly_one():
    assert year_fraction(ISDA, date(2024, 1, 1), date(2025, 1, 1)) == 1


# ---- 30/360 family ---------------------------------------------------------
def test_30_360_bond_feb_end():
    assert year_fraction(BOND, date(2024, 1, 31), date(2024, 2, 29)) == D(29, 360)

def test_bond_vs_30e_when_d2_is_31():
    assert year_fraction(BOND, date(2024, 2, 29), date(2024, 8, 31)) == D(182, 360)
    assert year_fraction(E360, date(2024, 2, 29), date(2024, 8, 31)) == D(181, 360)

def test_bond_d1_30_d2_31_adjusts_d2():
    assert day_count_days(BOND, date(2024, 4, 30), date(2024, 5, 31)) == 30

def test_bond_d1_29_leaves_d2_31_but_30e_does_not():
    assert day_count_days(BOND, date(2024, 1, 29), date(2024, 3, 31)) == 62
    assert day_count_days(E360, date(2024, 1, 29), date(2024, 3, 31)) == 61


# ---- ACT/ACT ICMA: fraction of a coupon period -----------------------------
def test_icma_quarter_of_semiannual_period():
    yf = year_fraction(ICMA, date(2024, 1, 24), date(2024, 4, 24), date(2024, 1, 24), date(2024, 7, 24), 2)
    assert yf == D(91, 364)

def test_icma_short_stub_uses_quasi_period():
    # issue 2024-03-10, first coupon 2024-06-15; quasi-period 2023-12-15 → 2024-06-15 (183 days)
    yf = year_fraction(ICMA, date(2024, 3, 10), date(2024, 6, 15), date(2023, 12, 15), date(2024, 6, 15), 2)
    assert yf == D(97, 366)


# ---- ACT/ACT SEBI: 366 if the coupon period [start, end) contains 29 Feb ----
def test_sebi_leap_period_uses_366():
    yf = year_fraction(SEBI, date(2023, 6, 1), date(2023, 12, 1), date(2023, 6, 1), date(2024, 6, 1))
    assert yf == D(183, 366)

def test_sebi_leap_year_but_no_feb29_in_period_uses_365():
    yf = year_fraction(SEBI, date(2024, 3, 1), date(2024, 9, 1), date(2024, 3, 1), date(2024, 9, 1))
    assert yf == D(184, 365)

def test_sebi_feb29_on_period_start_counts():
    yf = year_fraction(SEBI, date(2024, 2, 29), date(2024, 8, 29), date(2024, 2, 29), date(2025, 2, 28))
    assert yf == D(182, 366)

def test_sebi_feb29_on_period_end_does_not_count():
    yf = year_fraction(SEBI, date(2023, 8, 29), date(2024, 2, 29), date(2023, 8, 29), date(2024, 2, 29))
    assert yf == D(184, 365)


# ---- guards ----------------------------------------------------------------
def test_zero_length_is_zero_for_every_convention():
    for dc in DayCount:
        assert year_fraction(dc, date(2024, 5, 5), date(2024, 5, 5), date(2024, 1, 1), date(2024, 7, 1), 2) == 0

@pytest.mark.parametrize("dc", list(DayCount))
def test_end_before_start_raises(dc):
    with pytest.raises(ValueError):
        year_fraction(dc, date(2024, 5, 5), date(2024, 5, 4), date(2024, 1, 1), date(2024, 7, 1), 2)

def test_icma_requires_period_and_frequency():
    with pytest.raises(ValueError):
        year_fraction(ICMA, date(2024, 1, 24), date(2024, 4, 24))
    with pytest.raises(ValueError):
        year_fraction(ICMA, date(2024, 1, 24), date(2024, 4, 24), date(2024, 1, 24), date(2024, 7, 24))

def test_sebi_requires_period():
    with pytest.raises(ValueError):
        year_fraction(SEBI, date(2024, 1, 1), date(2024, 4, 1))

def test_icma_dates_outside_period_raise():
    with pytest.raises(ValueError):
        year_fraction(ICMA, date(2024, 1, 1), date(2024, 4, 24), date(2024, 1, 24), date(2024, 7, 24), 2)

def test_sebi_dates_outside_period_raise():
    with pytest.raises(ValueError):
        year_fraction(SEBI, date(2024, 1, 1), date(2024, 4, 24), date(2024, 1, 24), date(2024, 7, 24))
    with pytest.raises(ValueError):
        year_fraction(SEBI, date(2024, 1, 24), date(2024, 7, 25), date(2024, 1, 24), date(2024, 7, 24))


# ---- properties (out-of-sample inputs) -------------------------------------
dates = st.dates(min_value=date(1990, 1, 1), max_value=date(2100, 12, 31))

@given(st.sampled_from([DayCount.ACT_365F, DayCount.ACT_360, ISDA]), dates, dates, dates)
def test_actual_conventions_are_additive(dc, a, b, c):
    a, b, c = sorted((a, b, c))
    assert close(year_fraction(dc, a, b) + year_fraction(dc, b, c), year_fraction(dc, a, c))

@given(st.sampled_from(list(DayCount)), dates, dates)
def test_never_negative(dc, a, b):
    a, b = sorted((a, b))
    assert year_fraction(dc, a, b, a, b, 2) >= 0

@given(st.sampled_from([1, 2, 4, 12]), dates, st.integers(1, 400), st.data())
def test_icma_never_exceeds_one_period(f, ps, n, data):
    pe = ps + timedelta(days=n)
    s = ps + timedelta(days=data.draw(st.integers(0, n)))
    e = s + timedelta(days=data.draw(st.integers(0, (pe - s).days)))
    yf = year_fraction(ICMA, s, e, ps, pe, f)
    assert 0 <= yf <= D(1, f)


# ---- additional edge cases -------------------------------------------------
def test_unsupported_convention_raises():
    from bondengine.errors import UnsupportedConvention

    with pytest.raises(UnsupportedConvention):
        day_count_days("ACT/999", date(2024, 1, 1), date(2024, 2, 1))  # type: ignore[arg-type]
    with pytest.raises(UnsupportedConvention):
        year_fraction("ACT/999", date(2024, 1, 1), date(2024, 2, 1))  # type: ignore[arg-type]
    with pytest.raises(UnsupportedConvention):
        year_fraction("ACT/999", date(2024, 1, 1), date(2024, 1, 1))  # type: ignore[arg-type]


def test_day_count_days_end_before_start_raises():
    with pytest.raises(ValueError):
        day_count_days(DayCount.ACT_365F, date(2024, 5, 5), date(2024, 5, 4))


def test_icma_invalid_frequency_and_end_after_period_end():
    with pytest.raises(ValueError):
        year_fraction(ICMA, date(2024, 1, 24), date(2024, 4, 24), date(2024, 1, 24), date(2024, 7, 24), 0)
    with pytest.raises(ValueError):
        year_fraction(ICMA, date(2024, 1, 24), date(2024, 4, 24), date(2024, 1, 24), date(2024, 7, 24), True)
    with pytest.raises(ValueError):
        year_fraction(ICMA, date(2024, 1, 24), date(2024, 4, 24), date(2024, 1, 24), date(2024, 7, 24), 1.5)  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        year_fraction(ICMA, date(2024, 1, 24), date(2024, 7, 25), date(2024, 1, 24), date(2024, 7, 24), 2)


def test_isda_max_year_9999_does_not_overflow():
    yf = year_fraction(ISDA, date(9999, 1, 1), date(9999, 12, 31))
    assert yf == D(364, 365)


def test_sebi_century_non_leap_vs_leap():
    # 2100 is not a leap year -> 365; 2000 is a leap year -> 366
    yf_2100 = year_fraction(SEBI, date(2100, 1, 1), date(2100, 7, 1), date(2100, 1, 1), date(2100, 7, 1))
    yf_2000 = year_fraction(SEBI, date(2000, 1, 1), date(2000, 7, 1), date(2000, 1, 1), date(2000, 7, 1))
    assert yf_2100 == D(181, 365)
    assert yf_2000 == D(182, 366)


def test_isda_spans_three_years():
    yf = year_fraction(ISDA, date(2023, 6, 1), date(2025, 6, 1))
    assert close(yf, D(214, 365) + Decimal(1) + D(151, 365))


def test_engine_context_isolated_from_caller_precision():
    from decimal import localcontext

    with localcontext(prec=5):
        yf = year_fraction(DayCount.ACT_365F, date(2024, 1, 1), date(2024, 7, 1))
    assert yf == D(182, 365)
