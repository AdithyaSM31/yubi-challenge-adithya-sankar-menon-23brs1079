import json
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from bondengine.calendar import WEEKEND_ONLY, load_calendars
from bondengine.domain import BusinessDayConvention, DayCount, QuoteResult, YieldConvention
from bondengine.io import load_curve, load_quotes, load_term_sheets, write_results
from bondengine.pricing.reference import price_from_yield

REPO = Path(__file__).resolve().parents[1]
CALS = load_calendars(REPO / "data" / "calendars")
GOOD = {"bond_id": "A", "issue_date": "2024-01-15", "maturity_date": "2030-01-15",
        "coupon_rate": 0.0718, "frequency": 2, "day_count": "30/360-BOND"}


def _write_json(tmp_path, records) -> Path:
    path = tmp_path / "t.json"
    path.write_text(records if isinstance(records, str) else json.dumps(records), encoding="utf-8")
    return path


def _write_csv(tmp_path, text, name="q.csv") -> Path:
    path = tmp_path / name
    path.write_text(text, encoding="utf-8")
    return path


def test_json_float_coupon_is_exact_decimal(tmp_path):     # Review Focus 5
    terms, rej = load_term_sheets(_write_json(tmp_path, '[{"bond_id":"X","issue_date":"2024-01-01",'
        '"maturity_date":"2030-01-01","coupon_rate":0.0718,"frequency":2,"day_count":"30/360-BOND"}]'), CALS)
    assert rej == [] and terms[0].coupon_rate == Decimal("0.0718")


def test_optional_fields_are_parsed(tmp_path):
    rec = {**GOOD, "yield_convention": "XIRR", "payment_convention": "MODIFIED_FOLLOWING",
           "maturity_convention": "FOLLOWING", "calendar": "IN_SAMPLE", "end_of_month": False,
           "settlement_lag": 2, "ex_coupon_days": 15, "coupon_rate": 0, "amortization": [["2028-01-15", 25.5]]}
    (t,), rej = load_term_sheets(_write_json(tmp_path, [rec]), CALS)
    assert rej == []
    assert t.yield_convention is YieldConvention.XIRR and t.day_count is DayCount.THIRTY_360_BOND
    assert t.payment_convention is BusinessDayConvention.MODIFIED_FOLLOWING
    assert t.calendar == "IN_SAMPLE" and t.end_of_month is False and t.settlement_lag == 2
    assert t.coupon_rate == 0 and isinstance(t.coupon_rate, Decimal)
    assert t.amortization == ((date(2028, 1, 15), Decimal("25.5")),)


def test_bad_term_sheet_records_rejected_rest_loaded(tmp_path):   # Review Focus 5
    records = [
        GOOD,
        {**GOOD, "bond_id": "B", "day_count": "ACT/999"},
        {k: v for k, v in GOOD.items() if k != "maturity_date"} | {"bond_id": "C"},
        GOOD,                                                             # duplicate "A"
        {**GOOD, "bond_id": "D", "coupon": 0.07},                         # typo'd field name
        {**GOOD, "bond_id": "E", "calendar": "XX"},                       # calendar not loaded
        {**GOOD, "bond_id": "F", "frequency": 2.0},                       # float, not int
        {**GOOD, "bond_id": "G", "amortization": [["2027-03-01", 10]]},  # not a coupon date
        {**GOOD, "bond_id": "H", "issue_date": "2024/01/15"},
        {**GOOD, "bond_id": "I", "coupon_rate": "0.07"},                  # string, not number
        5,
    ]
    terms, rej = load_term_sheets(_write_json(tmp_path, records), CALS)
    assert [t.bond_id for t in terms] == ["A"]
    assert [r.record_id for r in rej] == ["B", "C", "A", "D", "E", "F", "G", "H", "I", "#10"]
    assert all(r.stage == "termsheet" and r.reason for r in rej)
    reasons = {r.record_id: r.reason for r in rej}
    for rid, word in [("B", "day_count"), ("C", "maturity_date"), ("D", "coupon"), ("E", "calendar"),
                      ("F", "frequency"), ("G", "amortization"), ("H", "issue_date"), ("I", "coupon_rate")]:
        assert word in reasons[rid], (rid, reasons[rid])


def test_nan_literal_is_rejected_not_crashing(tmp_path):
    text = json.dumps([GOOD]).replace("0.0718", "NaN")
    terms, rej = load_term_sheets(_write_json(tmp_path, text), CALS)
    assert terms == [] and "coupon_rate" in rej[0].reason


@pytest.mark.parametrize("text", ['{"bond_id": "A"}', "[", ""])
def test_unusable_term_sheet_file_raises(tmp_path, text):
    with pytest.raises(ValueError):
        load_term_sheets(_write_json(tmp_path, text), CALS)


def test_bad_quotes_rejected(tmp_path):
    text = ("\ufeffrow_id,bond_id,trade_date,quote_type,value\n"
            "q1,X,2026-12-03,PRICE,101.25\n"
            "q2,X,2026-12-03,PRICE,abc\n"
            "q3,NOPE,2026-12-03,PRICE,100\n"
            "q4,X,03-12-2026,PRICE,100\n"
            "q5,X,2026-12-03,BID,100\n"
            "q6,X,2026-12-03,YIELD,NaN\n"
            "q7,X,2026-12-03,PRICE,-1\n"
            "\n"
            "q1,X,2026-12-03,YIELD,0.07\n"
            "q8,X,2026-12-03\n"
            ",X,2026-12-03,PRICE,100\n"
            "q9,X,2026-12-03,YIELD, 0.0718 \n")
    quotes, rej = load_quotes(_write_csv(tmp_path, text), {"X"})
    assert [q.row_id for q in quotes] == ["q1", "q9"]
    assert quotes[1].value == Decimal("0.0718") and quotes[1].quote_type == "YIELD"
    assert [r.record_id for r in rej] == ["q2", "q3", "q4", "q5", "q6", "q7", "q1", "q8", "line 12"]
    assert all(r.stage == "quote" and r.reason for r in rej)


@pytest.mark.parametrize("header", ["row_id,bond_id,trade_date,type,value", "", "bond_id,row_id,trade_date,quote_type,value"])
def test_quote_header_must_match(tmp_path, header):
    with pytest.raises(ValueError):
        load_quotes(_write_csv(tmp_path, header + "\nq1,X,2026-12-03,PRICE,100\n"), {"X"})


def test_load_sample_curve():
    curve = load_curve(REPO / "data" / "sample" / "curve.csv")
    assert curve.pillars[0] == (Decimal("0.25"), Decimal("0.0640")) and len(curve.pillars) == 11


@pytest.mark.parametrize("body, where", [
    ("1,0.06\n2,abc\n", "line 3"),
    ("1,0.06\n0.5,0.05\n", "increasing"),
    ("1,0.06,7\n", "line 2"),
    ("", "curve"),
])
def test_bad_curve_raises_with_location(tmp_path, body, where):
    with pytest.raises(ValueError, match=where):
        load_curve(_write_csv(tmp_path, "t_years,zero_rate\n" + body, name="curve.csv"))


def test_write_results_rounds_half_even_and_uses_lf(tmp_path, gs2033):
    r = price_from_yield(gs2033, date(2026, 12, 4), Decimal("0.0718"), WEEKEND_ONLY)
    rows = [QuoteResult("q1", "YIELD", r, Decimal("0.001234567")), QuoteResult("q2", "YIELD", r, None)]
    from bondengine.domain import Rejection
    write_results(tmp_path / "out", rows, [Rejection("q9", "bad, \"quoted\" reason", "quote")], {"priced_quotes": 2})
    raw = (tmp_path / "out" / "results.csv").read_bytes()
    assert b"\r" not in raw
    header, first, second = raw.decode().splitlines()
    cols = dict(zip(header.split(","), first.split(",")))
    assert header.startswith("row_id,bond_id,settlement_date,quote_type,clean_price,dirty_price,accrued,yield_pct")
    assert cols["yield_pct"] == "7.1800" and cols["z_spread_bp"] == "12.35"
    assert cols["clean_price"] == str(r.clean_price.quantize(Decimal("0.0001")))
    assert cols["settlement_date"] == "2026-12-04" and second.endswith(",")
    assert header.endswith(",z_spread_bp,ytw_pct,workout_date") and second.endswith(",,,")
    rej = (tmp_path / "out" / "rejections.csv").read_text(encoding="utf-8").splitlines()
    assert rej == ["stage,record_id,reason", 'quote,q9,"bad, ""quoted"" reason"']
    assert json.loads((tmp_path / "out" / "report.json").read_text(encoding="utf-8")) == {"priced_quotes": 2}
