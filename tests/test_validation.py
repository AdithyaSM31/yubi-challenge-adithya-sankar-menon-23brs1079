import dataclasses
from datetime import date, datetime
from decimal import Decimal

import pytest

from bondengine.errors import (
    BondEngineError, InvalidTermSheet, SettlementOutOfRange, UnsupportedConvention, YieldNotFound,
)
from bondengine.validation import validate_term_sheet


def test_valid_term_sheet_passes(gs2033):
    validate_term_sheet(gs2033)


def test_zero_coupon_allowed(gs2033):
    validate_term_sheet(dataclasses.replace(gs2033, coupon_rate=Decimal("0")))


def test_exactly_100_years_allowed(gs2033):
    validate_term_sheet(dataclasses.replace(gs2033, maturity_date=date(2123, 7, 24)))


def test_100_years_from_feb29_issue_does_not_crash(gs2033):
    t = dataclasses.replace(gs2033, issue_date=date(2000, 2, 29), maturity_date=date(2010, 2, 28))
    validate_term_sheet(t)


def test_term_sheet_is_immutable(gs2033):
    with pytest.raises(dataclasses.FrozenInstanceError):
        gs2033.coupon_rate = Decimal("0.08")


def test_error_hierarchy():
    for err in (InvalidTermSheet, SettlementOutOfRange, YieldNotFound, UnsupportedConvention):
        assert issubclass(err, BondEngineError)


BAD = {
    "coupon_negative":      {"coupon_rate": Decimal("-0.01")},
    "coupon_100pct":        {"coupon_rate": Decimal("1")},
    "coupon_nan":           {"coupon_rate": Decimal("NaN")},
    "coupon_is_float":      {"coupon_rate": 0.07},
    "frequency_3":          {"frequency": 3},
    "frequency_0":          {"frequency": 0},
    "bond_id_empty":        {"bond_id": ""},
    "maturity_eq_issue":    {"maturity_date": date(2023, 7, 24)},
    "maturity_before":      {"maturity_date": date(2020, 1, 1)},
    "tenor_over_100y":      {"maturity_date": date(2123, 7, 25)},
    "lag_negative":         {"settlement_lag": -1},
    "lag_6":                {"settlement_lag": 6},
    "ex_coupon_negative":   {"ex_coupon_days": -1},
    "ex_coupon_31":         {"ex_coupon_days": 31},
    "amort_over_100":       {"amortization": ((date(2028, 7, 24), Decimal("60")), (date(2030, 7, 24), Decimal("50")))},
    "amort_zero_amount":    {"amortization": ((date(2028, 7, 24), Decimal("0")),)},
    "amort_unsorted":       {"amortization": ((date(2030, 7, 24), Decimal("10")), (date(2028, 7, 24), Decimal("10")))},
    "amort_at_maturity":    {"amortization": ((date(2033, 7, 24), Decimal("10")),)},
    "call_price_zero":      {"call_schedule": ((date(2028, 7, 24), Decimal("0")),)},
    "call_after_maturity":  {"call_schedule": ((date(2034, 1, 24), Decimal("100")),)},
    "day_count_unknown_str":  {"day_count": "ACT/999"},
    "day_count_none":         {"day_count": None},
    "yield_conv_bad":         {"yield_convention": "CONTINUOUS"},
    "payment_conv_bad":       {"payment_convention": "NEAREST"},
    "maturity_conv_none":     {"maturity_convention": None},
    "calendar_empty":         {"calendar": ""},
    "eom_not_bool":           {"end_of_month": "yes"},
    "amort_triple":           {"amortization": ((date(2028, 7, 24), Decimal("10"), 1),)},
    "amort_bare_date":        {"amortization": (date(2028, 7, 24),)},
    "call_single":            {"call_schedule": ((date(2028, 7, 24),),)},
    "amort_exactly_100":      {"amortization": ((date(2028, 7, 24), Decimal("100")),)},
}


@pytest.mark.parametrize("change", BAD.values(), ids=BAD.keys())
def test_invalid_term_sheets_rejected(gs2033, change):
    with pytest.raises(InvalidTermSheet):
        validate_term_sheet(dataclasses.replace(gs2033, **change))


def test_error_message_names_the_field(gs2033):
    with pytest.raises(InvalidTermSheet, match="frequency"):
        validate_term_sheet(dataclasses.replace(gs2033, frequency=3))


def test_100_years_from_feb29_boundary(gs2033):
    validate_term_sheet(
        dataclasses.replace(gs2033, issue_date=date(2000, 2, 29), maturity_date=date(2100, 2, 28))
    )
    with pytest.raises(InvalidTermSheet, match="maturity_date"):
        validate_term_sheet(
            dataclasses.replace(gs2033, issue_date=date(2000, 2, 29), maturity_date=date(2100, 3, 1))
        )


def test_amortization_total_below_100_allowed(gs2033):
    t = dataclasses.replace(
        gs2033,
        amortization=((date(2028, 7, 24), Decimal("50")), (date(2030, 7, 24), Decimal("49"))),
    )
    validate_term_sheet(t)


@pytest.mark.parametrize(
    "change",
    [
        {"frequency": True},
        {"settlement_lag": True},
        {"ex_coupon_days": True},
        {"bond_id": "   "},
        {"coupon_rate": Decimal("Infinity")},
        {"coupon_rate": Decimal("-Infinity")},
        {"amortization": ((date(2023, 7, 24), Decimal("10")),)},
        {"amortization": ((date(2028, 7, 24), Decimal("10")), (date(2028, 7, 24), Decimal("10")))},
        {"amortization": ((date(2028, 7, 24), Decimal("NaN")),)},
        {"amortization": ((date(2028, 7, 24), -Decimal("10")),)},
        {"call_schedule": ((date(2023, 7, 24), Decimal("100")),)},
        {"call_schedule": ((date(2033, 7, 24), Decimal("100")),)},
        {"call_schedule": ((date(2030, 7, 24), Decimal("100")), (date(2028, 7, 24), Decimal("100")))},
        {"call_schedule": ((date(2028, 7, 24), Decimal("NaN")),)},
        {"coupon_rate": Decimal("sNaN")},
        {"issue_date": datetime(2023, 7, 24)},
        {"maturity_date": datetime(2033, 7, 24)},
        {"amortization": ((datetime(2028, 7, 24), Decimal("10")),)},
        {"call_schedule": ((datetime(2028, 7, 24), Decimal("100")),)},
        {"calendar": None},
        {"calendar": "   "},
        {"end_of_month": 1},
        {"amortization": None},
        {"call_schedule": None},
        {"amortization": ((date(2028, 7, 24), Decimal("50")), (date(2030, 7, 24), Decimal("50")))},
    ],
    ids=[
        "frequency_bool",
        "lag_bool",
        "ex_coupon_bool",
        "bond_id_whitespace",
        "coupon_inf",
        "coupon_neg_inf",
        "amort_at_issue",
        "amort_duplicate_date",
        "amort_nan",
        "amort_negative",
        "call_at_issue",
        "call_at_maturity",
        "call_unsorted",
        "call_nan",
        "coupon_snan",
        "issue_date_datetime",
        "maturity_date_datetime",
        "amort_date_datetime",
        "call_date_datetime",
        "calendar_none",
        "calendar_whitespace",
        "eom_int_1",
        "amort_none",
        "call_none",
        "amort_two_tranches_sum_100",
    ],
)
def test_additional_invalid_edge_cases(gs2033, change):
    with pytest.raises(InvalidTermSheet):
        validate_term_sheet(dataclasses.replace(gs2033, **change))
