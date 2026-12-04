from __future__ import annotations

import csv
import json
import re
from collections.abc import Mapping, Sequence, Set as AbstractSet
from datetime import date
from decimal import ROUND_HALF_EVEN, Decimal, InvalidOperation
from pathlib import Path
from typing import TypeVar

from bondengine.calendar import HolidayCalendar
from bondengine.domain import (
    BusinessDayConvention,
    DayCount,
    Quote,
    QuoteResult,
    Rejection,
    TermSheet,
    YieldConvention,
)
from bondengine.errors import BondEngineError, InvalidTermSheet
from bondengine.precision import engine_context
from bondengine.pricing.curve import ZeroCurve
from bondengine.schedule import generate_schedule
from bondengine.validation import validate_term_sheet

_ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

_REQUIRED_TS_FIELDS = frozenset(
    {"bond_id", "issue_date", "maturity_date", "coupon_rate", "frequency", "day_count"}
)
_OPTIONAL_TS_FIELDS = frozenset(
    {
        "yield_convention",
        "payment_convention",
        "maturity_convention",
        "calendar",
        "end_of_month",
        "settlement_lag",
        "ex_coupon_days",
        "amortization",
        "call_schedule",
    }
)
_ALLOWED_TS_FIELDS = _REQUIRED_TS_FIELDS | _OPTIONAL_TS_FIELDS

_QUOTE_HEADER = ["row_id", "bond_id", "trade_date", "quote_type", "value"]
_CURVE_HEADER = ["t_years", "zero_rate"]
_RESULTS_HEADER = [
    "row_id",
    "bond_id",
    "settlement_date",
    "quote_type",
    "clean_price",
    "dirty_price",
    "accrued",
    "yield_pct",
    "macaulay_duration",
    "modified_duration",
    "convexity",
    "dv01",
    "price_yield_elasticity",
    "z_spread_bp",
    "ytw_pct",
    "workout_date",
]

_Q4 = Decimal("0.0001")
_Q6 = Decimal("0.000001")
_Q2 = Decimal("0.01")

_E = TypeVar("_E", DayCount, BusinessDayConvention, YieldConvention)


def _parse_iso_date(raw: object, field: str) -> date:
    if not isinstance(raw, str) or not _ISO_DATE_RE.match(raw):
        raise InvalidTermSheet(f"{field}: must be an ISO YYYY-MM-DD string (got {raw!r})")
    try:
        return date.fromisoformat(raw)
    except ValueError as exc:
        raise InvalidTermSheet(f"{field}: invalid calendar date {raw!r}") from exc


def _parse_decimal(raw: object, field: str) -> Decimal:
    if isinstance(raw, Decimal):
        return raw
    if type(raw) is int:
        return Decimal(raw)
    raise InvalidTermSheet(f"{field}: must be a JSON number (got {raw!r})")


def _parse_enum(raw: object, enum_cls: type[_E], field: str) -> _E:
    if not isinstance(raw, str):
        allowed = ", ".join(m.value for m in enum_cls)
        raise InvalidTermSheet(f"{field}: must be one of {allowed} (got {raw!r})")
    try:
        return enum_cls(raw)
    except ValueError as exc:
        allowed = ", ".join(m.value for m in enum_cls)
        raise InvalidTermSheet(f"{field}: must be one of {allowed} (got {raw!r})") from exc


def _parse_date_amount_schedule(raw: object, field: str) -> tuple[tuple[date, Decimal], ...]:
    if not isinstance(raw, list):
        raise InvalidTermSheet(f"{field}: must be a JSON array of [date, amount] pairs")
    entries: list[tuple[date, Decimal]] = []
    for item in raw:
        if not isinstance(item, list) or len(item) != 2:
            raise InvalidTermSheet(f"{field}: each entry must be [date, amount] (got {item!r})")
        d = _parse_iso_date(item[0], field)
        amt = _parse_decimal(item[1], field)
        entries.append((d, amt))
    return tuple(entries)


def _q(val: Decimal, quant: Decimal) -> str:
    return str(val.quantize(quant, rounding=ROUND_HALF_EVEN))


def load_term_sheets(
    path: Path, calendars: Mapping[str, HolidayCalendar]
) -> tuple[list[TermSheet], list[Rejection]]:
    with path.open("r", encoding="utf-8-sig") as fh:
        data = json.load(fh, parse_float=Decimal, parse_constant=Decimal)

    if not isinstance(data, list):
        raise ValueError(f"{path.name}: top-level JSON must be an array")

    terms: list[TermSheet] = []
    rejections: list[Rejection] = []
    seen_ids: set[str] = set()

    for idx, raw in enumerate(data):
        raw_id = raw.get("bond_id") if isinstance(raw, dict) else None
        record_id = raw_id if isinstance(raw_id, str) and raw_id.strip() else f"#{idx}"
        try:
            if not isinstance(raw, dict):
                raise InvalidTermSheet(f"record #{idx}: must be a JSON object")

            extra = set(raw) - _ALLOWED_TS_FIELDS
            if extra:
                raise InvalidTermSheet(f"unknown field(s): {', '.join(sorted(extra))}")

            missing = _REQUIRED_TS_FIELDS - set(raw)
            if missing:
                raise InvalidTermSheet(f"missing required field(s): {', '.join(sorted(missing))}")

            kwargs: dict[str, object] = {
                "bond_id": raw["bond_id"],
                "issue_date": _parse_iso_date(raw["issue_date"], "issue_date"),
                "maturity_date": _parse_iso_date(raw["maturity_date"], "maturity_date"),
                "coupon_rate": _parse_decimal(raw["coupon_rate"], "coupon_rate"),
                "frequency": raw["frequency"],
                "day_count": _parse_enum(raw["day_count"], DayCount, "day_count"),
            }

            if "yield_convention" in raw:
                kwargs["yield_convention"] = _parse_enum(
                    raw["yield_convention"], YieldConvention, "yield_convention"
                )
            if "payment_convention" in raw:
                kwargs["payment_convention"] = _parse_enum(
                    raw["payment_convention"], BusinessDayConvention, "payment_convention"
                )
            if "maturity_convention" in raw:
                kwargs["maturity_convention"] = _parse_enum(
                    raw["maturity_convention"], BusinessDayConvention, "maturity_convention"
                )
            if "calendar" in raw:
                kwargs["calendar"] = raw["calendar"]
            if "end_of_month" in raw:
                kwargs["end_of_month"] = raw["end_of_month"]
            if "settlement_lag" in raw:
                kwargs["settlement_lag"] = raw["settlement_lag"]
            if "ex_coupon_days" in raw:
                kwargs["ex_coupon_days"] = raw["ex_coupon_days"]
            if "amortization" in raw:
                kwargs["amortization"] = _parse_date_amount_schedule(
                    raw["amortization"], "amortization"
                )
            if "call_schedule" in raw:
                kwargs["call_schedule"] = _parse_date_amount_schedule(
                    raw["call_schedule"], "call_schedule"
                )

            term = TermSheet(**kwargs)  # type: ignore[arg-type]
            validate_term_sheet(term)
            if term.calendar not in calendars:
                raise InvalidTermSheet(f"calendar: unknown calendar {term.calendar!r}")
            generate_schedule(term, calendars[term.calendar])

            if term.bond_id in seen_ids:
                raise InvalidTermSheet(f"bond_id: duplicate {term.bond_id!r}")
            seen_ids.add(term.bond_id)
            terms.append(term)
        except BondEngineError as exc:
            rejections.append(Rejection(record_id=record_id, reason=str(exc), stage="termsheet"))

    return terms, rejections


def load_quotes(
    path: Path, known_ids: AbstractSet[str]
) -> tuple[list[Quote], list[Rejection]]:
    quotes: list[Quote] = []
    rejections: list[Rejection] = []
    seen_ids: set[str] = set()

    with path.open("r", encoding="utf-8-sig", newline="") as fh:
        reader = csv.reader(fh)
        header_row = next(reader, None)
        if header_row is None or [c.strip() for c in header_row] != _QUOTE_HEADER:
            raise ValueError(
                f"{path.name}: header must be {','.join(_QUOTE_HEADER)} (got {header_row!r})"
            )

        for row in reader:
            cells = [c.strip() for c in row]
            if not cells or all(c == "" for c in cells):
                continue

            if len(cells) != 5:
                rid = cells[0] if cells and cells[0] else f"line {reader.line_num}"
                rejections.append(
                    Rejection(record_id=rid, reason=f"expected 5 columns (got {len(cells)})", stage="quote")
                )
                continue

            row_id, bond_id, raw_date, quote_type, raw_value = cells
            if not row_id:
                rejections.append(
                    Rejection(
                        record_id=f"line {reader.line_num}",
                        reason="row_id: must be non-empty",
                        stage="quote",
                    )
                )
                continue

            if row_id in seen_ids:
                rejections.append(
                    Rejection(record_id=row_id, reason=f"row_id: duplicate {row_id!r}", stage="quote")
                )
                continue
            seen_ids.add(row_id)

            if bond_id not in known_ids:
                rejections.append(
                    Rejection(
                        record_id=row_id,
                        reason=f"bond_id: unknown bond {bond_id!r}",
                        stage="quote",
                    )
                )
                continue

            if not _ISO_DATE_RE.match(raw_date):
                rejections.append(
                    Rejection(
                        record_id=row_id,
                        reason=f"trade_date: must be ISO YYYY-MM-DD (got {raw_date!r})",
                        stage="quote",
                    )
                )
                continue
            try:
                trade_date = date.fromisoformat(raw_date)
            except ValueError:
                rejections.append(
                    Rejection(
                        record_id=row_id,
                        reason=f"trade_date: invalid calendar date {raw_date!r}",
                        stage="quote",
                    )
                )
                continue

            if quote_type not in ("PRICE", "YIELD"):
                rejections.append(
                    Rejection(
                        record_id=row_id,
                        reason=f"quote_type: must be PRICE or YIELD (got {quote_type!r})",
                        stage="quote",
                    )
                )
                continue

            try:
                val = Decimal(raw_value)
            except (InvalidOperation, ValueError):
                rejections.append(
                    Rejection(
                        record_id=row_id,
                        reason=f"value: invalid decimal {raw_value!r}",
                        stage="quote",
                    )
                )
                continue

            if not val.is_finite():
                rejections.append(
                    Rejection(record_id=row_id, reason=f"value: must be finite (got {raw_value!r})", stage="quote")
                )
                continue

            if quote_type == "PRICE" and val <= 0:
                rejections.append(
                    Rejection(record_id=row_id, reason=f"value: PRICE must be > 0 (got {val})", stage="quote")
                )
                continue

            quotes.append(
                Quote(
                    row_id=row_id,
                    bond_id=bond_id,
                    trade_date=trade_date,
                    quote_type=quote_type,  # type: ignore[arg-type]
                    value=val,
                )
            )

    return quotes, rejections


def load_curve(path: Path) -> ZeroCurve:
    pillars: list[tuple[Decimal, Decimal]] = []
    with path.open("r", encoding="utf-8-sig", newline="") as fh:
        reader = csv.reader(fh)
        header_row = next(reader, None)
        if header_row is None or [c.strip() for c in header_row] != _CURVE_HEADER:
            raise ValueError(
                f"{path.name}: header must be {','.join(_CURVE_HEADER)} (got {header_row!r})"
            )

        for row in reader:
            if not row or all(not c.strip() for c in row):
                continue
            if len(row) != 2:
                raise ValueError(f"{path.name} line {reader.line_num}: expected 2 columns")
            t_str, r_str = row[0].strip(), row[1].strip()
            try:
                t_val = Decimal(t_str)
                r_val = Decimal(r_str)
            except (InvalidOperation, ValueError) as exc:
                raise ValueError(
                    f"{path.name} line {reader.line_num}: invalid decimal ({t_str!r}, {r_str!r})"
                ) from exc
            pillars.append((t_val, r_val))

    try:
        return ZeroCurve(tuple(pillars))
    except ValueError as exc:
        raise ValueError(f"{path.name}: {exc}") from exc


def write_results(
    out_dir: Path,
    results: Sequence[QuoteResult],
    rejections: Sequence[Rejection],
    report: Mapping[str, object],
) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)

    with (
        (out_dir / "results.csv").open("w", encoding="utf-8", newline="") as fh,
        engine_context(),
    ):
        writer = csv.writer(fh, lineterminator="\n")
        writer.writerow(_RESULTS_HEADER)
        for qr in results:
            res = qr.result
            risk = res.risk
            z_str = "" if qr.z_spread is None else _q(qr.z_spread * Decimal(10000), _Q2)
            ytw_str = "" if qr.ytw is None else _q(qr.ytw.yield_ * Decimal(100), _Q4)
            wdate_str = "" if qr.ytw is None else qr.ytw.workout_date.isoformat()
            writer.writerow(
                [
                    qr.row_id,
                    res.bond_id,
                    res.settlement_date.isoformat(),
                    qr.quote_type,
                    _q(res.clean_price, _Q4),
                    _q(res.dirty_price, _Q4),
                    _q(res.accrued, _Q4),
                    _q(res.yield_ * Decimal(100), _Q4),
                    _q(risk.macaulay_duration, _Q6),
                    _q(risk.modified_duration, _Q6),
                    _q(risk.convexity, _Q6),
                    _q(risk.dv01, _Q6),
                    _q(risk.price_yield_elasticity, _Q6),
                    z_str,
                    ytw_str,
                    wdate_str,
                ]
            )

    with (out_dir / "rejections.csv").open("w", encoding="utf-8", newline="") as fh:
        writer = csv.writer(fh, lineterminator="\n")
        writer.writerow(["stage", "record_id", "reason"])
        for rej in rejections:
            writer.writerow([rej.stage, rej.record_id, rej.reason])

    (out_dir / "report.json").write_text(
        json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
