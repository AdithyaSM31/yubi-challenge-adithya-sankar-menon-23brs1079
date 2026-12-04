from __future__ import annotations

import csv
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path

from bondengine.domain import BusinessDayConvention
from bondengine.errors import DateOutOfRange, UnsupportedConvention

_MAX_ROLL_DAYS = 366


@dataclass(frozen=True, slots=True)
class HolidayCalendar:
    name: str
    holidays: frozenset[date]
    weekend: frozenset[int] = frozenset({5, 6})  # Monday=0 ... Sunday=6

    def __post_init__(self) -> None:
        if not isinstance(self.holidays, frozenset):
            raise ValueError(
                f"holidays must be a frozenset of dates (got {type(self.holidays).__name__})"
            )
        if not isinstance(self.weekend, frozenset):
            raise ValueError(
                f"weekend must be a frozenset of ints (got {type(self.weekend).__name__})"
            )
        for h in self.holidays:
            if type(h) is not date:
                raise ValueError(f"Holiday must be a datetime.date, not {type(h).__name__}: {h!r}")
        for w in self.weekend:
            if type(w) is not int or not (0 <= w <= 6):
                raise ValueError(f"Weekend weekday must be an int in 0..6 (got {w!r})")
        if len(self.weekend) >= 7:
            raise ValueError("Weekend cannot cover all 7 days of the week")

    def is_business_day(self, d: date) -> bool:
        return d.weekday() not in self.weekend and d not in self.holidays

    def _roll(self, d: date, step: int) -> date:
        delta = timedelta(days=step)
        cur = d
        for _ in range(_MAX_ROLL_DAYS):
            if self.is_business_day(cur):
                return cur
            if (step > 0 and cur == date.max) or (step < 0 and cur == date.min):
                raise DateOutOfRange(
                    f"No business day found within date bounds from {d} (calendar={self.name!r})"
                )
            cur += delta
        raise DateOutOfRange(
            f"No business day found within {_MAX_ROLL_DAYS} days of {d} (calendar={self.name!r})"
        )

    def adjust(self, d: date, conv: BusinessDayConvention) -> date:
        match conv:
            case BusinessDayConvention.UNADJUSTED:
                return d
            case BusinessDayConvention.FOLLOWING:
                return self._roll(d, 1)
            case BusinessDayConvention.PRECEDING:
                return self._roll(d, -1)
            case BusinessDayConvention.MODIFIED_FOLLOWING:
                try:
                    adj = self._roll(d, 1)
                except ValueError:
                    if d.year == date.max.year and d.month == date.max.month:
                        return self._roll(d, -1)
                    raise
                if (adj.year, adj.month) != (d.year, d.month):
                    return self._roll(d, -1)
                return adj
            case _:
                raise UnsupportedConvention(f"Unsupported business-day convention: {conv!r}")

    def add_business_days(self, d: date, n: int) -> date:
        if type(n) is not int:
            raise ValueError(f"n must be an int (got {n!r})")
        if n == 0:
            return d
        delta = timedelta(days=1 if n > 0 else -1)
        remaining = abs(n)
        cur = d
        streak = 0
        while remaining > 0:
            if (n > 0 and cur == date.max) or (n < 0 and cur == date.min):
                raise DateOutOfRange(f"Cannot add {n} business days from {d}: date out of range")
            cur += delta
            if self.is_business_day(cur):
                remaining -= 1
                streak = 0
            else:
                streak += 1
                if streak >= _MAX_ROLL_DAYS:
                    raise DateOutOfRange(
                        f"No business day found within {_MAX_ROLL_DAYS} days of {cur} "
                        f"(calendar={self.name!r})"
                    )
        return cur


WEEKEND_ONLY = HolidayCalendar("WEEKEND", frozenset())


def load_calendar(path: Path, name: str) -> HolidayCalendar:
    holidays: set[date] = set()
    header_seen = False

    with path.open("r", encoding="utf-8-sig", newline="") as f:
        for lineno, raw_line in enumerate(f, start=1):
            stripped = raw_line.strip()
            if not stripped or stripped.startswith("#"):
                continue

            row = next(csv.reader([raw_line]))
            if not header_seen:
                header_seen = True
                if row and row[0].strip().lower() == "date":
                    continue

            if not row or not row[0].strip():
                raise ValueError(f"{path.name} line {lineno}: missing date")

            raw_date = row[0].strip()
            try:
                holidays.add(date.fromisoformat(raw_date))
            except ValueError as exc:
                raise ValueError(f"{path.name} line {lineno}: invalid date {raw_date!r}") from exc

    return HolidayCalendar(name=name, holidays=frozenset(holidays))


def load_calendars(directory: Path) -> dict[str, HolidayCalendar]:
    if not directory.is_dir():
        raise FileNotFoundError(f"Calendar directory does not exist: {directory}")
    calendars: dict[str, HolidayCalendar] = {"WEEKEND": WEEKEND_ONLY}
    for p in sorted(directory.glob("*.csv")):
        if p.stem == "WEEKEND":
            raise ValueError(f"Reserved calendar name 'WEEKEND' in {p}")
        calendars[p.stem] = load_calendar(p, p.stem)
    return calendars
