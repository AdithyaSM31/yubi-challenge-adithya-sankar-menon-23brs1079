from datetime import date
from decimal import Decimal

import pytest

from bondengine.calendar import WEEKEND_ONLY, HolidayCalendar
from bondengine.domain import DayCount
from bondengine.errors import InvalidTermSheet
from bondengine.schedule import add_months, generate_schedule
from conftest import make
from helpers import close

ICMA, SEBI = DayCount.ACT_ACT_ICMA, DayCount.ACT_ACT_SEBI


# ---- add_months --------------------------------------------------------------
@pytest.mark.parametrize("anchor, months, eom, expected", [
    (date(2024, 1, 31), 1, False, date(2024, 2, 29)),    # clip to short month
    (date(2024, 2, 29), 12, False, date(2025, 2, 28)),   # leap day -> non-leap year
    (date(2024, 2, 29), 6, True, date(2024, 8, 31)),     # month-end anchor stays month-end
    (date(2024, 2, 29), 6, False, date(2024, 8, 29)),    # without EOM keep the day
    (date(2024, 4, 30), -2, True, date(2024, 2, 29)),    # negative months
    (date(2024, 1, 15), -1, False, date(2023, 12, 15)),  # across a year boundary
    (date(2024, 5, 30), 2, True, date(2024, 7, 30)),     # EOM only applies if anchor IS month-end
])
def test_add_months(anchor, months, eom, expected):
    assert add_months(anchor, months, eom) == expected


# ---- regular schedules -------------------------------------------------------
def test_regular_semiannual_count_and_bounds(gs2033):
    s = generate_schedule(gs2033, WEEKEND_ONLY)
    assert len(s) == 20
    assert (s[0].accrual_start, s[0].accrual_end) == (date(2023, 7, 24), date(2024, 1, 24))
    assert s[-1].accrual_end == date(2033, 7, 24) and s[-1].principal == 100
    assert all(p.coupon == Decimal("3.59") for p in s)            # 30/360: exactly c/f
    assert all(p.principal == 0 for p in s[:-1])

def test_icma_regular_coupons_are_exactly_c_over_f():
    t = make(date(2023, 7, 24), date(2033, 7, 24), 2, c="0.0718", dc=ICMA)
    assert all(p.coupon == Decimal("3.59") for p in generate_schedule(t, WEEKEND_ONLY))

def test_sebi_annual_coupon_is_full_rate_in_leap_and_normal_years():
    t = make(date(2023, 6, 1), date(2028, 6, 1), 1, c="0.10", dc=SEBI)
    assert all(p.coupon == Decimal("10") for p in generate_schedule(t, WEEKEND_ONLY))

def test_act365f_semiannual_coupon_depends_on_days():
    t = make(date(2024, 1, 1), date(2026, 1, 1), 2, c="0.07", dc=DayCount.ACT_365F)
    s = generate_schedule(t, WEEKEND_ONLY)
    assert close(s[0].coupon, Decimal(100) * Decimal("0.07") * Decimal(182) / Decimal(365))

def test_zero_coupon_bond():
    t = make(date(2024, 1, 1), date(2026, 1, 1), 2, c="0", dc=ICMA)
    s = generate_schedule(t, WEEKEND_ONLY)
    assert [p.coupon for p in s] == [0, 0, 0, 0] and s[-1].principal == 100

def test_monthly_eom_schedule_hits_every_month_end():
    t = make(date(2024, 1, 31), date(2025, 1, 31), 12, eom=True)
    ends = [p.accrual_end for p in generate_schedule(t, WEEKEND_ONLY)]
    assert len(ends) == 12 and date(2024, 2, 29) in ends and date(2024, 4, 30) in ends


# ---- month-end and no-drift (Review Focus 4) --------------------------------
def test_eom_feb29_maturity_no_drift():
    t = make(date(2025, 8, 31), date(2028, 2, 29), 2, eom=True)
    ends = [p.accrual_end for p in generate_schedule(t, WEEKEND_ONLY)]
    assert ends == [date(2026, 2, 28), date(2026, 8, 31), date(2027, 2, 28),
                    date(2027, 8, 31), date(2028, 2, 29)]

def test_no_eom_anchor_day_29_gives_short_stub():
    t = make(date(2025, 8, 31), date(2028, 2, 29), 2, eom=False)
    s = generate_schedule(t, WEEKEND_ONLY)
    assert [p.accrual_end for p in s][:2] == [date(2026, 2, 28), date(2026, 8, 29)]
    assert len(s) == 5 and s[0].accrual_start == date(2025, 8, 31)

def test_anchor_day_31_does_not_drift_after_february():
    t = make(date(2025, 8, 31), date(2027, 8, 31), 2, eom=False)
    ends = [p.accrual_end for p in generate_schedule(t, WEEKEND_ONLY)]
    assert ends == [date(2026, 2, 28), date(2026, 8, 31), date(2027, 2, 28), date(2027, 8, 31)]


# ---- stubs -------------------------------------------------------------------
def test_short_first_stub_icma_coupon_uses_quasi_period():
    t = make(date(2024, 3, 10), date(2027, 6, 15), 2, c="0.08", dc=ICMA)
    s = generate_schedule(t, WEEKEND_ONLY)
    assert len(s) == 7 and (s[0].accrual_start, s[0].accrual_end) == (date(2024, 3, 10), date(2024, 6, 15))
    assert close(s[0].coupon, Decimal(100) * Decimal("0.08") * Decimal(97) / (2 * Decimal(183)))
    assert s[1].coupon == Decimal("4")                             # regular after the stub


def test_ref_start_is_quasi_date_for_stub_and_accrual_start_otherwise():
    t = make(date(2024, 3, 10), date(2027, 6, 15), 2, c="0.08", dc=ICMA)
    s = generate_schedule(t, WEEKEND_ONLY)
    assert s[0].ref_start == date(2023, 12, 15)
    assert all(p.ref_start == p.accrual_start for p in s[1:])


# ---- business days -----------------------------------------------------------
def test_payment_dates_adjusted_accrual_dates_not():
    t = make(date(2024, 3, 16), date(2025, 3, 16), 2)
    s = generate_schedule(t, WEEKEND_ONLY)
    assert s[0].payment_date == date(2024, 9, 16)
    assert s[1].accrual_end == date(2025, 3, 16) and s[1].payment_date == date(2025, 3, 14)  # PRECEDING at maturity

def test_coupon_on_holiday_pays_next_day_without_extra_interest():
    cal = HolidayCalendar("T", frozenset({date(2024, 9, 16)}))
    t = make(date(2024, 3, 16), date(2025, 3, 16), 2, calendar="T")
    s = generate_schedule(t, cal)
    assert s[0].accrual_end == date(2024, 9, 16) and s[0].payment_date == date(2024, 9, 17)
    assert s[0].coupon == Decimal("3.5")

def test_calendar_name_mismatch_rejected(gs2033):
    with pytest.raises(ValueError):
        generate_schedule(gs2033, HolidayCalendar("OTHER", frozenset()))


# ---- amortization ------------------------------------------------------------
def test_amortization_reduces_notional_and_coupon():
    t = make(date(2024, 1, 1), date(2027, 1, 1), 1, c="0.10", dc=ICMA,
             amortization=((date(2026, 1, 1), Decimal("40")),))
    s = generate_schedule(t, WEEKEND_ONLY)
    assert [p.notional for p in s] == [100, 100, 60]
    assert [p.principal for p in s] == [0, 40, 60]
    assert [p.coupon for p in s] == [10, 10, 6]

def test_amortization_date_not_on_schedule_rejected():
    t = make(date(2024, 1, 1), date(2027, 1, 1), 1, amortization=((date(2025, 6, 1), Decimal("40")),))
    with pytest.raises(InvalidTermSheet):
        generate_schedule(t, WEEKEND_ONLY)

def test_invalid_term_sheet_rejected_before_generation(gs2033):
    import dataclasses
    with pytest.raises(InvalidTermSheet):
        generate_schedule(dataclasses.replace(gs2033, frequency=3), WEEKEND_ONLY)


def test_single_period_short_stub_icma():
    t = make(date(2024, 3, 10), date(2024, 6, 15), 2, c="0.08", dc=ICMA)
    s = generate_schedule(t, WEEKEND_ONLY)
    assert len(s) == 1
    assert s[0].accrual_start == date(2024, 3, 10)
    assert s[0].accrual_end == date(2024, 6, 15)
    assert s[0].principal == Decimal("100")
    assert close(s[0].coupon, Decimal(100) * Decimal("0.08") * Decimal(97) / (2 * Decimal(183)))


def test_icma_stub_convention_pinned_to_quasi_period():
    # Pin backward quasi-period ICMA stub convention (even on single-period or EOM stubs,
    # where QuantLib's single-period ActualActual(Bond) heuristic diverges).
    single = make(date(2024, 3, 10), date(2024, 6, 15), 2, c="0.08", dc=ICMA)
    s_single = generate_schedule(single, WEEKEND_ONLY)
    assert s_single[0].ref_start == date(2023, 12, 15)

    eom_stub = make(date(2024, 3, 10), date(2025, 2, 28), 2, c="0.08", dc=ICMA, eom=True)
    s_eom = generate_schedule(eom_stub, WEEKEND_ONLY)
    assert s_eom[0].ref_start == date(2024, 2, 29)
    assert close(s_eom[0].coupon, Decimal(100) * Decimal("0.08") * Decimal(174) / (2 * Decimal(184)))


def test_multiple_amortization_steps():
    t = make(
        date(2024, 1, 1),
        date(2027, 1, 1),
        1,
        c="0.10",
        dc=ICMA,
        amortization=((date(2025, 1, 1), Decimal("20")), (date(2026, 1, 1), Decimal("30"))),
    )
    s = generate_schedule(t, WEEKEND_ONLY)
    assert [p.notional for p in s] == [Decimal("100"), Decimal("80"), Decimal("50")]
    assert [p.principal for p in s] == [Decimal("20"), Decimal("30"), Decimal("50")]
    assert [p.coupon for p in s] == [Decimal("10"), Decimal("8"), Decimal("5")]

