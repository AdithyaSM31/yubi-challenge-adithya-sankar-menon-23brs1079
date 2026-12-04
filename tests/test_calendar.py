from datetime import date, datetime, timedelta
from pathlib import Path

import pytest
from hypothesis import given, strategies as st

from bondengine.calendar import WEEKEND_ONLY, HolidayCalendar, load_calendar, load_calendars
from bondengine.domain import BusinessDayConvention as BDC

HOL_MON = HolidayCalendar("T", frozenset({date(2025, 3, 17)}))  # Monday 17 Mar 2025 is a holiday


# ---- is_business_day -------------------------------------------------------
def test_business_day_basics():
    assert WEEKEND_ONLY.is_business_day(date(2025, 3, 14))       # Friday
    assert not WEEKEND_ONLY.is_business_day(date(2025, 3, 15))   # Saturday
    assert not WEEKEND_ONLY.is_business_day(date(2025, 3, 16))   # Sunday
    assert not HOL_MON.is_business_day(date(2025, 3, 17))        # holiday


# ---- adjust ----------------------------------------------------------------
def test_following_saturday_to_monday():
    assert WEEKEND_ONLY.adjust(date(2025, 3, 15), BDC.FOLLOWING) == date(2025, 3, 17)

def test_preceding_sunday_to_friday():
    assert WEEKEND_ONLY.adjust(date(2025, 3, 16), BDC.PRECEDING) == date(2025, 3, 14)

def test_following_skips_weekend_then_holiday():
    assert HOL_MON.adjust(date(2025, 3, 15), BDC.FOLLOWING) == date(2025, 3, 18)

def test_modified_following_stays_in_month_when_it_can():
    assert WEEKEND_ONLY.adjust(date(2025, 3, 15), BDC.MODIFIED_FOLLOWING) == date(2025, 3, 17)

def test_modified_following_rolls_back_at_month_end():
    assert WEEKEND_ONLY.adjust(date(2025, 5, 31), BDC.FOLLOWING) == date(2025, 6, 2)
    assert WEEKEND_ONLY.adjust(date(2025, 5, 31), BDC.MODIFIED_FOLLOWING) == date(2025, 5, 30)

def test_holiday_is_skipped():
    cal = HolidayCalendar("T", frozenset({date(2024, 9, 16)}))
    assert cal.adjust(date(2024, 9, 16), BDC.FOLLOWING) == date(2024, 9, 17)

def test_unadjusted_is_identity():
    assert WEEKEND_ONLY.adjust(date(2025, 3, 15), BDC.UNADJUSTED) == date(2025, 3, 15)

@pytest.mark.parametrize("conv", list(BDC))
def test_business_day_never_moves(conv):
    assert WEEKEND_ONLY.adjust(date(2025, 3, 14), conv) == date(2025, 3, 14)

def test_endless_holidays_raise_instead_of_hanging():
    start = date(2025, 1, 1)
    cal = HolidayCalendar("ALL", frozenset(start + timedelta(days=i) for i in range(400)))
    with pytest.raises(ValueError):
        cal.adjust(start, BDC.FOLLOWING)


# ---- add_business_days -----------------------------------------------------
def test_add_business_days_over_weekend():
    assert WEEKEND_ONLY.add_business_days(date(2025, 3, 14), 1) == date(2025, 3, 17)
    assert WEEKEND_ONLY.add_business_days(date(2025, 3, 14), 3) == date(2025, 3, 19)

def test_add_business_days_skips_holiday():
    assert HOL_MON.add_business_days(date(2025, 3, 14), 1) == date(2025, 3, 18)

def test_add_business_days_zero_and_negative():
    assert WEEKEND_ONLY.add_business_days(date(2025, 3, 15), 0) == date(2025, 3, 15)
    assert WEEKEND_ONLY.add_business_days(date(2025, 3, 17), -1) == date(2025, 3, 14)


# ---- construction guards ---------------------------------------------------
def test_all_week_weekend_rejected():
    with pytest.raises(ValueError):
        HolidayCalendar("X", frozenset(), frozenset(range(7)))

def test_bad_weekday_number_rejected():
    with pytest.raises(ValueError):
        HolidayCalendar("X", frozenset(), frozenset({7}))

def test_datetime_holiday_rejected():
    with pytest.raises(ValueError):
        HolidayCalendar("X", frozenset({datetime(2025, 3, 17)}))


# ---- loading ---------------------------------------------------------------
def test_load_calendar_skips_comments_and_blanks(tmp_path):
    p = tmp_path / "IN.csv"
    p.write_text("# comment\ndate,description\n2025-03-17,Holi\n\n2025-08-15,Independence Day\n")
    cal = load_calendar(p, "IN")
    assert cal.name == "IN" and cal.holidays == {date(2025, 3, 17), date(2025, 8, 15)}

def test_load_calendar_bad_row_names_the_line(tmp_path):
    p = tmp_path / "BAD.csv"
    p.write_text("date,description\n2025-03-17,ok\n17/03/2025,bad\n")
    with pytest.raises(ValueError, match="line 3"):
        load_calendar(p, "BAD")

def test_load_calendars_includes_weekend_and_sample():
    cals = load_calendars(Path("data/calendars"))
    assert "WEEKEND" in cals and "IN_SAMPLE" in cals
    assert date(2025, 8, 15) in cals["IN_SAMPLE"].holidays


# ---- properties ------------------------------------------------------------
dates = st.dates(min_value=date(1990, 1, 1), max_value=date(2100, 12, 31))

@given(dates, st.sampled_from([BDC.FOLLOWING, BDC.MODIFIED_FOLLOWING, BDC.PRECEDING]))
def test_adjusted_date_is_business_day_and_close(d, conv):
    r = WEEKEND_ONLY.adjust(d, conv)
    assert WEEKEND_ONLY.is_business_day(r) and abs((r - d).days) <= 3

@given(dates)
def test_direction_and_month_rules(d):
    assert WEEKEND_ONLY.adjust(d, BDC.FOLLOWING) >= d
    assert WEEKEND_ONLY.adjust(d, BDC.PRECEDING) <= d
    assert WEEKEND_ONLY.adjust(d, BDC.MODIFIED_FOLLOWING).month == d.month

@given(dates, st.integers(-30, 30))
def test_add_then_subtract_round_trips(d, n):
    d = WEEKEND_ONLY.adjust(d, BDC.FOLLOWING)
    assert WEEKEND_ONLY.add_business_days(WEEKEND_ONLY.add_business_days(d, n), -n) == d


# ---- additional edge cases -------------------------------------------------
def test_add_business_days_endless_holidays_raises():
    start = date(2025, 1, 1)
    cal = HolidayCalendar("ALL", frozenset(start + timedelta(days=i) for i in range(400)))
    with pytest.raises(ValueError):
        cal.add_business_days(start, 1)


def test_add_business_days_rejects_non_int():
    with pytest.raises(ValueError):
        WEEKEND_ONLY.add_business_days(date(2025, 3, 14), True)
    with pytest.raises(ValueError):
        WEEKEND_ONLY.add_business_days(date(2025, 3, 14), 1.5)  # type: ignore[arg-type]


def test_bool_weekday_number_rejected():
    with pytest.raises(ValueError):
        HolidayCalendar("X", frozenset(), frozenset({True}))


def test_unsupported_bdc_raises():
    from bondengine.errors import UnsupportedConvention

    with pytest.raises(UnsupportedConvention):
        WEEKEND_ONLY.adjust(date(2025, 3, 15), "NEXT_DAY")  # type: ignore[arg-type]


def test_load_calendar_line_number_accounts_for_comments_and_blanks(tmp_path):
    p = tmp_path / "IN.csv"
    p.write_text("# c1\n\n# c2\ndate,description\n2025-03-17,ok\n\nbad-date,oops\n")
    with pytest.raises(ValueError, match="line 7"):
        load_calendar(p, "IN")


def test_date_overflow_is_an_engine_error():
    from bondengine.errors import DateOutOfRange

    with pytest.raises(DateOutOfRange):
        WEEKEND_ONLY.add_business_days(date.max, 1)


def test_date_bounds_raise_value_error_instead_of_overflow():
    cal_max = HolidayCalendar("MAX", frozenset({date.max}))
    with pytest.raises(ValueError):
        cal_max.adjust(date.max, BDC.FOLLOWING)
    assert cal_max.adjust(date.max, BDC.MODIFIED_FOLLOWING) == date(9999, 12, 30)
    with pytest.raises(ValueError):
        WEEKEND_ONLY.add_business_days(date.max, 1)

    cal_min = HolidayCalendar("MIN", frozenset({date.min}))
    with pytest.raises(ValueError):
        cal_min.adjust(date.min, BDC.PRECEDING)
    with pytest.raises(ValueError):
        WEEKEND_ONLY.add_business_days(date.min, -1)


def test_non_frozenset_holidays_or_weekend_rejected():
    with pytest.raises(ValueError, match="frozenset"):
        HolidayCalendar("X", {date(2025, 3, 17)})  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="frozenset"):
        HolidayCalendar("X", frozenset(), {5, 6})  # type: ignore[arg-type]


def test_load_calendar_handles_utf8_bom(tmp_path):
    p = tmp_path / "BOM.csv"
    p.write_bytes("\ufeffdate,description\n2025-03-17,Holi\n".encode("utf-8"))
    cal = load_calendar(p, "BOM")
    assert cal.holidays == frozenset({date(2025, 3, 17)})


def test_load_calendars_missing_directory_raises(tmp_path):
    with pytest.raises(FileNotFoundError):
        load_calendars(tmp_path / "does_not_exist")


def test_load_calendars_reserved_weekend_name_rejected(tmp_path):
    (tmp_path / "WEEKEND.csv").write_text("date,description\n2025-03-17,Holi\n")
    with pytest.raises(ValueError, match="WEEKEND"):
        load_calendars(tmp_path)



