from __future__ import annotations

import calendar
from datetime import date
from decimal import Decimal

from bondengine.domain import DayCount
from bondengine.errors import UnsupportedConvention
from bondengine.precision import engine_context


def day_count_days(dc: DayCount, start: date, end: date) -> int:
    if end < start:
        raise ValueError(f"end ({end}) must not be before start ({start})")

    match dc:
        case DayCount.THIRTY_360_BOND:
            d1 = min(start.day, 30)
            d2 = 30 if d1 == 30 and end.day == 31 else end.day
            return 360 * (end.year - start.year) + 30 * (end.month - start.month) + (d2 - d1)
        case DayCount.THIRTY_E_360:
            d1 = min(start.day, 30)
            d2 = min(end.day, 30)
            return 360 * (end.year - start.year) + 30 * (end.month - start.month) + (d2 - d1)
        case (
            DayCount.ACT_365F
            | DayCount.ACT_360
            | DayCount.ACT_ACT_ISDA
            | DayCount.ACT_ACT_ICMA
            | DayCount.ACT_ACT_SEBI
        ):
            return (end - start).days
        case _:
            raise UnsupportedConvention(f"Unsupported day-count convention: {dc!r}")


def year_fraction(
    dc: DayCount,
    start: date,
    end: date,
    period_start: date | None = None,
    period_end: date | None = None,
    frequency: int | None = None,
) -> Decimal:
    if end < start:
        raise ValueError(f"end ({end}) must not be before start ({start})")

    if dc == DayCount.ACT_ACT_ICMA:
        if period_start is None or period_end is None or frequency is None:
            raise ValueError("ACT/ACT-ICMA requires period_start, period_end, and frequency")
        if type(frequency) is not int or frequency <= 0:
            raise ValueError(f"frequency must be a positive int (got {frequency!r})")
        if period_end < period_start:
            raise ValueError(f"period_end ({period_end}) must not be before period_start ({period_start})")
        if start < period_start or end > period_end:
            raise ValueError(
                f"[{start}, {end}] must lie within coupon period [{period_start}, {period_end}]"
            )
    elif dc == DayCount.ACT_ACT_SEBI:
        if period_start is None or period_end is None:
            raise ValueError("ACT/ACT-SEBI requires period_start and period_end")
        if period_end < period_start:
            raise ValueError(f"period_end ({period_end}) must not be before period_start ({period_start})")
        if start < period_start or end > period_end:
            raise ValueError(
                f"[{start}, {end}] must lie within coupon period [{period_start}, {period_end}]"
            )

    if start == end:
        match dc:
            case (
                DayCount.ACT_365F
                | DayCount.ACT_360
                | DayCount.THIRTY_360_BOND
                | DayCount.THIRTY_E_360
                | DayCount.ACT_ACT_ISDA
                | DayCount.ACT_ACT_ICMA
                | DayCount.ACT_ACT_SEBI
            ):
                return Decimal(0)
            case _:
                raise UnsupportedConvention(f"Unsupported day-count convention: {dc!r}")

    with engine_context():
        match dc:
            case DayCount.ACT_365F:
                return Decimal((end - start).days) / Decimal(365)
            case DayCount.ACT_360:
                return Decimal((end - start).days) / Decimal(360)
            case DayCount.THIRTY_360_BOND | DayCount.THIRTY_E_360:
                return Decimal(day_count_days(dc, start, end)) / Decimal(360)
            case DayCount.ACT_ACT_ISDA:
                total = Decimal(0)
                cur = start
                for year in range(start.year, end.year + 1):
                    seg_end = end if year == end.year else date(year + 1, 1, 1)
                    seg_days = (seg_end - cur).days
                    if seg_days:
                        denom = 366 if calendar.isleap(year) else 365
                        total += Decimal(seg_days) / Decimal(denom)
                    cur = seg_end
                return total
            case DayCount.ACT_ACT_ICMA:
                assert period_start is not None and period_end is not None and frequency is not None
                days = (end - start).days
                period_days = (period_end - period_start).days
                return Decimal(days) / Decimal(frequency * period_days)
            case DayCount.ACT_ACT_SEBI:
                assert period_start is not None and period_end is not None
                has_feb29 = any(
                    calendar.isleap(y) and period_start <= date(y, 2, 29) < period_end
                    for y in range(period_start.year, period_end.year + 1)
                )
                base = 366 if has_feb29 else 365
                return Decimal((end - start).days) / Decimal(base)
            case _:
                raise UnsupportedConvention(f"Unsupported day-count convention: {dc!r}")
