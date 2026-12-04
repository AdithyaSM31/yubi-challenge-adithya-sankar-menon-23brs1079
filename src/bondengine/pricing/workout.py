from __future__ import annotations

from datetime import date
from decimal import Decimal

from bondengine.calendar import HolidayCalendar
from bondengine.domain import TermSheet, WorkoutYield
from bondengine.errors import SettlementOutOfRange, YieldNotFound
from bondengine.precision import engine_context
from bondengine.pricing.reference import Y_MAX, dirty_price, solve_yield
from bondengine.projection import project


def yields_to_workout(
    term: TermSheet, settle: date, clean: Decimal, cal: HolidayCalendar
) -> tuple[WorkoutYield, ...]:
    """Compute yields for every open call date (in date order) and final maturity."""
    if not isinstance(clean, Decimal) or not clean.is_finite() or clean <= 0:
        raise YieldNotFound(f"Clean price {clean!r} must be a finite Decimal > 0")

    with engine_context():
        full_proj = project(term, settle, cal)
        dirty = clean + full_proj.accrued

        results: list[WorkoutYield] = []
        for call_date, call_price in term.call_schedule:
            try:
                call_proj = project(term, settle, cal, redeem_at=(call_date, call_price))
            except SettlementOutOfRange:
                continue

            if dirty < dirty_price(call_proj, Y_MAX):
                continue

            try:
                y_call = solve_yield(call_proj, dirty)
            except YieldNotFound as exc:
                raise YieldNotFound(f"call {call_date}: {exc}") from exc

            results.append(
                WorkoutYield(
                    workout_date=call_date,
                    redemption_price=call_price,
                    yield_=y_call,
                )
            )

        y_mat = solve_yield(full_proj, dirty)
        results.append(
            WorkoutYield(
                workout_date=term.maturity_date,
                redemption_price=Decimal(100),
                yield_=y_mat,
            )
        )
        return tuple(results)


def yield_to_worst(
    term: TermSheet, settle: date, clean: Decimal, cal: HolidayCalendar
) -> WorkoutYield:
    """Return the lowest-yielding open workout (ties broken by earlier workout_date)."""
    workouts = yields_to_workout(term, settle, clean, cal)
    return min(workouts, key=lambda w: (w.yield_, w.workout_date))
