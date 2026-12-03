from datetime import date
from decimal import Decimal

import pytest

from bondengine.calendar import WEEKEND_ONLY, HolidayCalendar
from bondengine.domain import BusinessDayConvention, DayCount, YieldConvention
from bondengine.errors import InvalidTermSheet, SettlementOutOfRange
from bondengine.projection import project, settlement_date
from conftest import make
from helpers import D, close

ICMA, SEBI = DayCount.ACT_ACT_ICMA, DayCount.ACT_ACT_SEBI


def gs_icma(**kw):
    return make(date(2023, 7, 24), date(2033, 7, 24), 2, c="0.0718", dc=ICMA, **kw)


# ---- settlement date ---------------------------------------------------------
def test_settlement_t_plus_1_over_weekend(gs2033):
    assert settlement_date(gs2033, date(2025, 3, 14), WEEKEND_ONLY) == date(2025, 3, 17)


def test_weekend_trade_is_booked_next_business_day(gs2033):
    assert settlement_date(gs2033, date(2025, 3, 15), WEEKEND_ONLY) == date(2025, 3, 18)


def test_t_plus_0_weekend_trade_settles_monday():
    t = make(date(2023, 7, 24), date(2033, 7, 24), 2, settlement_lag=0)
    assert settlement_date(t, date(2025, 3, 15), WEEKEND_ONLY) == date(2025, 3, 17)


def test_settlement_skips_holiday():
    cal = HolidayCalendar("T", frozenset({date(2025, 3, 17)}))
    t = make(date(2023, 7, 24), date(2033, 7, 24), 2, calendar="T")
    assert settlement_date(t, date(2025, 3, 14), cal) == date(2025, 3, 18)


def test_settlement_calendar_mismatch_raises(gs2033):
    with pytest.raises(ValueError):
        settlement_date(gs2033, date(2025, 3, 14), HolidayCalendar("OTHER", frozenset()))


# ---- accrued and exponents ---------------------------------------------------
def test_accrued_icma_quarter_period():
    p = project(gs_icma(), date(2024, 4, 24), WEEKEND_ONLY)
    assert p.accrued == Decimal("1.795")
    assert p.exponents[0] == D(91, 182) and p.base == 2
    assert len(p.amounts) == 19 and p.amounts[-1] == Decimal("103.59")


def test_accrued_sebi_leap_period_and_xirr_exponent():
    t = make(date(2023, 6, 1), date(2028, 6, 1), 1, c="0.10", dc=SEBI, yc=YieldConvention.XIRR)
    p = project(t, date(2023, 12, 1), WEEKEND_ONLY)
    assert p.accrued == Decimal("5.0") and p.base == 1
    assert p.payment_dates[0] == date(2024, 6, 3)                  # 1 Jun 2024 is a Saturday
    assert close(p.exponents[0], D(185, 365))                      # actual days to the PAYMENT date


def test_on_coupon_date_accrued_zero_and_that_coupon_excluded(gs2033):
    p = project(gs2033, date(2024, 1, 24), WEEKEND_ONLY)
    assert p.accrued == 0 and len(p.amounts) == 19 and p.exponents[0] == 1


def test_on_issue_date():
    p = project(gs_icma(), date(2023, 7, 24), WEEKEND_ONLY)
    assert p.accrued == 0 and len(p.amounts) == 20 and p.exponents == tuple(Decimal(k) for k in range(1, 21))


def test_stub_accrued_and_exponent_use_quasi_period():
    t = make(date(2024, 3, 10), date(2027, 6, 15), 2, c="0.08", dc=ICMA)
    p = project(t, date(2024, 4, 10), WEEKEND_ONLY)
    assert close(p.accrued, Decimal(100) * Decimal("0.08") * Decimal(31) / (2 * Decimal(183)))
    assert close(p.exponents[0], D(66, 183))                       # DSC / E, E = quasi period


def test_amortized_notional_drives_accrued():
    t = make(date(2024, 1, 1), date(2027, 1, 1), 1, c="0.10", dc=ICMA,
             amortization=((date(2026, 1, 1), Decimal("40")),))
    p = project(t, date(2026, 7, 2), WEEKEND_ONLY)
    assert close(p.accrued, Decimal(6) * D(182, 365))
    assert p.amounts == (Decimal(66),)


def test_one_day_30_360_stub_with_zero_day_count_does_not_crash():
    t = make(date(2024, 1, 30), date(2025, 1, 31), 12, dc=DayCount.THIRTY_360_BOND, eom=True)
    p = project(t, date(2024, 1, 30), WEEKEND_ONLY)
    assert p.accrued == 0


def test_30_360_settle_on_31st_uses_e_minus_a():
    t = make(date(2024, 1, 15), date(2026, 1, 15), 2, c="0.08", dc=DayCount.THIRTY_360_BOND)
    p = project(t, date(2024, 5, 31), WEEKEND_ONLY)
    # E = 180, A = 30*(5-1) + (31-15) = 136 -> DSC = E - A = 44 (not 45 from yf(settle, end))
    assert p.exponents[0] == D(44, 180)


# ---- ex-coupon (Review Focus 3) ---------------------------------------------
def test_ex_coupon_window():
    p = project(gs_icma(ex_coupon_days=15), date(2024, 7, 15), WEEKEND_ONLY)
    assert close(p.accrued, -(Decimal("7.18") * Decimal(9) / Decimal(364)))
    assert len(p.amounts) == 18                                    # 19 remaining, current one dropped
    assert close(p.exponents[0], 1 + D(9, 182))                    # k=2 → (2-1) + w


def test_record_date_boundary():
    t = gs_icma(ex_coupon_days=15)                                 # payment 2024-07-24 → record 2024-07-09
    assert len(project(t, date(2024, 7, 8), WEEKEND_ONLY).amounts) == 19
    assert len(project(t, date(2024, 7, 9), WEEKEND_ONLY).amounts) == 18
    assert project(t, date(2024, 7, 8), WEEKEND_ONLY).accrued > 0
    assert project(t, date(2024, 7, 9), WEEKEND_ONLY).accrued < 0


def test_ex_coupon_preceding_coupon_on_non_maturity_date():
    # Coupon accrual_end 2024-09-15 (Sunday); if payment_convention=PRECEDING, paid 2024-09-13.
    # Settlement on 2024-09-14 with ex_coupon_days=0 is after payment_date, so coupon is dropped.
    from dataclasses import replace
    from bondengine.domain import BusinessDayConvention
    t = replace(
        make(date(2024, 3, 15), date(2025, 3, 15), 2, c="0.08", dc=ICMA),
        payment_convention=BusinessDayConvention.PRECEDING,
    )
    p = project(t, date(2024, 9, 14), WEEKEND_ONLY)
    assert len(p.amounts) == 1
    assert p.accrued < 0


# ---- settlement range (Review Focus 1) --------------------------------------
@pytest.mark.parametrize("settle", [date(2023, 7, 23), date(2033, 7, 24), date(2034, 1, 1)])
def test_settlement_out_of_range(gs2033, settle):
    with pytest.raises(SettlementOutOfRange):
        project(gs2033, settle, WEEKEND_ONLY)


def test_maturity_paid_early_on_holiday():
    t = make(date(2024, 3, 16), date(2025, 3, 16), 2)              # maturity Sunday → paid Friday 14th
    assert len(project(t, date(2025, 3, 13), WEEKEND_ONLY).amounts) == 1
    for settle in (date(2025, 3, 14), date(2025, 3, 15)):           # on/after the actual payment
        with pytest.raises(SettlementOutOfRange):
            project(t, settle, WEEKEND_ONLY)


def test_ex_coupon_final_period_raises_settlement_out_of_range():
    t = make(date(2024, 1, 1), date(2025, 1, 1), 1, c="0.10", dc=ICMA, ex_coupon_days=15)
    with pytest.raises(SettlementOutOfRange):
        project(t, date(2024, 12, 20), WEEKEND_ONLY)


def test_ex_coupon_amortizing_period_drops_coupon_and_principal():
    t = make(
        date(2024, 1, 1),
        date(2026, 1, 1),
        1,
        c="0.10",
        dc=ICMA,
        ex_coupon_days=15,
        amortization=((date(2025, 1, 1), Decimal("40")),),
    )
    p = project(t, date(2024, 12, 20), WEEKEND_ONLY)
    assert p.amounts == (Decimal("66"),)
    assert p.accrued < 0


def test_settlement_invalid_term_sheet_raises():
    t = make(date(2023, 7, 24), date(2033, 7, 24), 2, settlement_lag=-1)
    with pytest.raises(InvalidTermSheet):
        settlement_date(t, date(2025, 3, 14), WEEKEND_ONLY)


def test_maturity_following_on_maturity_date_raises():
    from dataclasses import replace
    t = replace(
        make(date(2024, 3, 15), date(2025, 3, 15), 2),
        maturity_convention=BusinessDayConvention.FOLLOWING,
    )
    with pytest.raises(SettlementOutOfRange):
        project(t, date(2025, 3, 15), WEEKEND_ONLY)
