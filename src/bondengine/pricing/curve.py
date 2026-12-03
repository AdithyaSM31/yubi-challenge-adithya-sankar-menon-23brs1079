from __future__ import annotations

from bisect import bisect_right
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from bondengine.calendar import HolidayCalendar
from bondengine.domain import TermSheet
from bondengine.errors import SpreadNotFound
from bondengine.precision import engine_context
from bondengine.projection import project

Z_MIN = Decimal("-0.10")
Z_MAX = Decimal("5")

_CONVERGENCE_TOL = Decimal("1e-28")
_INITIAL_GUESS = Decimal("0")
_MAX_ITER = 200
_DAYS_PER_YEAR = Decimal(365)


@dataclass(frozen=True, slots=True)
class ZeroCurve:
    pillars: tuple[tuple[Decimal, Decimal], ...]  # (t_years, continuously-compounded zero rate)

    def __post_init__(self) -> None:
        if type(self.pillars) is not tuple or not self.pillars:
            raise ValueError("pillars must be a non-empty tuple of (t_years, zero_rate) pairs")
        prev_t: Decimal | None = None
        for entry in self.pillars:
            if type(entry) is not tuple or len(entry) != 2:
                raise ValueError(f"Each pillar must be a 2-tuple (got {entry!r})")
            t, r = entry
            if not isinstance(t, Decimal) or not t.is_finite() or t <= 0:
                raise ValueError(f"Pillar time must be a finite Decimal > 0 (got {t!r})")
            if not isinstance(r, Decimal) or not r.is_finite():
                raise ValueError(f"Pillar rate must be a finite Decimal (got {r!r})")
            if prev_t is not None and t <= prev_t:
                raise ValueError(f"Pillar times must be strictly increasing ({t} after {prev_t})")
            prev_t = t

    def zero_rate(self, t: Decimal) -> Decimal:
        """Continuously-compounded zero rate at t years (linear in r*t, flat outside pillars)."""
        if not isinstance(t, Decimal) or not t.is_finite() or t < 0:
            raise ValueError(f"Time t must be a finite Decimal >= 0 (got {t!r})")

        with engine_context():
            if t <= self.pillars[0][0]:
                return self.pillars[0][1]
            if t >= self.pillars[-1][0]:
                return self.pillars[-1][1]

            times = [p[0] for p in self.pillars]
            idx = bisect_right(times, t)
            t0, r0 = self.pillars[idx - 1]
            if t == t0:
                return r0
            t1, r1 = self.pillars[idx]
            rt0 = r0 * t0
            rt1 = r1 * t1
            rt = rt0 + (t - t0) / (t1 - t0) * (rt1 - rt0)
            return rt / t

    def discount(self, t: Decimal) -> Decimal:
        """Discount factor exp(-r(t) * t)."""
        r = self.zero_rate(t)
        with engine_context():
            if t == 0:
                return Decimal(1)
            return (-r * t).exp()


def _curve_cashflows(
    term: TermSheet, settle: date, curve: ZeroCurve, cal: HolidayCalendar
) -> tuple[Decimal, list[tuple[Decimal, int]]]:
    proj = project(term, settle, cal)
    flows: list[tuple[Decimal, int]] = []
    for a, pay_date in zip(proj.amounts, proj.payment_dates):
        n_i = (pay_date - settle).days
        t_i = Decimal(n_i) / _DAYS_PER_YEAR
        flows.append((a * curve.discount(t_i), n_i))
    return proj.accrued, flows


def _price_and_deriv(flows: list[tuple[Decimal, int]], z: Decimal) -> tuple[Decimal, Decimal]:
    q = (-z / _DAYS_PER_YEAR).exp()
    p = Decimal(0)
    dp = Decimal(0)
    for a_df, n_i in flows:
        pv = a_df * (q ** n_i)
        p += pv
        dp -= pv * (Decimal(n_i) / _DAYS_PER_YEAR)
    return p, dp


def price_from_curve(
    term: TermSheet,
    settle: date,
    curve: ZeroCurve,
    cal: HolidayCalendar,
    z_spread: Decimal = Decimal(0),
) -> Decimal:
    """Dirty price of a bond off a zero curve with parallel continuous spread z_spread."""
    if not isinstance(z_spread, Decimal) or not z_spread.is_finite():
        raise SpreadNotFound(f"Non-finite z-spread: {z_spread!r}")

    with engine_context():
        _, flows = _curve_cashflows(term, settle, curve, cal)
        if z_spread == 0:
            return sum((a_df for a_df, _ in flows), Decimal(0))
        q = (-z_spread / _DAYS_PER_YEAR).exp()
        return sum((a_df * (q ** n_i) for a_df, n_i in flows), Decimal(0))


def solve_z_spread(
    term: TermSheet, settle: date, clean: Decimal, curve: ZeroCurve, cal: HolidayCalendar
) -> Decimal:
    """Solve for parallel continuous z-spread in [Z_MIN, Z_MAX] matching clean price."""
    if not isinstance(clean, Decimal) or not clean.is_finite() or clean <= 0:
        raise SpreadNotFound(f"Clean price {clean!r} must be a finite Decimal > 0")

    with engine_context():
        accrued, flows = _curve_cashflows(term, settle, curve, cal)
        if not flows:
            raise SpreadNotFound("no cash flows")
        target = clean + accrued

        p_lo, _ = _price_and_deriv(flows, Z_MIN)
        p_hi, _ = _price_and_deriv(flows, Z_MAX)
        if p_lo == p_hi:
            raise SpreadNotFound("price does not depend on z-spread: every remaining cash flow is due now")
        if target > p_lo or target < p_hi:
            raise SpreadNotFound(
                f"Dirty price {target} outside reachable range [{p_hi}, {p_lo}]"
            )
        if target == p_lo:
            return Z_MIN
        if target == p_hi:
            return Z_MAX

        lo, hi = Z_MIN, Z_MAX
        z = min(max(_INITIAL_GUESS, lo), hi)

        for _ in range(_MAX_ITER):
            p_z, dp_z = _price_and_deriv(flows, z)
            f = p_z - target
            if f == 0:
                return z

            if f > 0:
                lo = z
            else:
                hi = z

            if dp_z == 0:
                z_new = (lo + hi) / 2
            else:
                z_new = z - f / dp_z
                if not (lo < z_new < hi):
                    z_new = (lo + hi) / 2

            if abs(z_new - z) < _CONVERGENCE_TOL or (hi - lo) < _CONVERGENCE_TOL:
                return z_new
            z = z_new

        raise SpreadNotFound("did not converge")
