from __future__ import annotations

from datetime import date
from decimal import Decimal

from bondengine.calendar import HolidayCalendar
from bondengine.domain import PricingResult, Projection, RiskMeasures, TermSheet
from bondengine.errors import YieldNotFound
from bondengine.precision import engine_context
from bondengine.projection import project

Y_MIN = Decimal("-0.10")
Y_MAX = Decimal("5")

_CONVERGENCE_TOL = Decimal("1e-28")
_INITIAL_GUESS = Decimal("0.07")
_MAX_ITER = 200


def is_yield_sensitive(proj: Projection) -> bool:
    """True if the price depends on the yield: some positive flow is not due now."""
    return any(a > 0 and e > 0 for a, e in zip(proj.amounts, proj.exponents))


def _validate_yield_input(y: Decimal) -> None:
    if not isinstance(y, Decimal) or not y.is_finite():
        raise YieldNotFound(f"Non-finite yield: {y}")


def _discount_factors(exponents: tuple[Decimal, ...], factor: Decimal) -> list[Decimal]:
    """Compute factor ** (-e) for each exponent using at most one fractional power for unit-spaced or XIRR flows."""
    if not exponents:
        return []
    if factor == 1:
        return [Decimal(1)] * len(exponents)

    one = Decimal(1)
    tol = Decimal("1e-28")
    unit_spaced = all(abs((b - a) - one) <= tol for a, b in zip(exponents, exponents[1:]))
    if unit_spaced:
        inv_factor = one / factor
        e0 = exponents[0]
        v = one if e0 == 0 else factor ** (-e0)
        out = [v]
        for _ in exponents[1:]:
            v = v * inv_factor
            out.append(v)
        return out

    d365 = Decimal(365)
    days = [(e * d365).to_integral_value() for e in exponents]
    if all(d / d365 == e for d, e in zip(days, exponents)):
        q = factor ** (Decimal(-1) / d365)
        return [q ** int(d) for d in days]

    inv_factor = one / factor
    e0 = exponents[0]
    v = one if e0 == 0 else factor ** (-e0)
    out = [v]
    prev_e = e0
    for e in exponents[1:]:
        if abs((e - prev_e) - one) <= tol:
            v = v * inv_factor
        else:
            v = factor ** (-e)
        out.append(v)
        prev_e = e
    return out


def _price_and_deriv(proj: Projection, y: Decimal) -> tuple[Decimal, Decimal]:
    if not proj.amounts:
        raise YieldNotFound("no cash flows")
    _validate_yield_input(y)
    g = Decimal(proj.base)
    factor = Decimal(1) + y / g
    if factor <= 0:
        raise YieldNotFound(f"Yield {y} makes 1 + y/g <= 0")
    p = Decimal(0)
    dp = Decimal(0)
    for a, e, v in zip(proj.amounts, proj.exponents, _discount_factors(proj.exponents, factor)):
        pv = a * v
        p += pv
        dp += pv * (-e / g) / factor
    return p, dp


def dirty_price(proj: Projection, y: Decimal) -> Decimal:
    if not proj.amounts:
        raise YieldNotFound("no cash flows")
    _validate_yield_input(y)
    with engine_context():
        g = Decimal(proj.base)
        factor = Decimal(1) + y / g
        if factor <= 0:
            raise YieldNotFound(f"Yield {y} makes 1 + y/g <= 0")
        p = Decimal(0)
        for a, v in zip(proj.amounts, _discount_factors(proj.exponents, factor)):
            p += a * v
        return p


def dirty_price_derivative(proj: Projection, y: Decimal) -> Decimal:
    with engine_context():
        _, dp = _price_and_deriv(proj, y)
        return dp


def solve_yield(proj: Projection, dirty: Decimal) -> Decimal:
    if not proj.amounts:
        raise YieldNotFound("no cash flows")
    if not isinstance(dirty, Decimal) or not dirty.is_finite():
        raise YieldNotFound(f"Non-finite dirty price: {dirty}")

    with engine_context():
        p_lo = dirty_price(proj, Y_MIN)
        p_hi = dirty_price(proj, Y_MAX)
        if p_lo == p_hi:
            raise YieldNotFound("price does not depend on yield: every remaining cash flow is due now")

        if dirty > p_lo or dirty < p_hi:
            raise YieldNotFound(
                f"Dirty price {dirty} outside reachable range [{p_hi}, {p_lo}]"
            )
        if dirty == p_lo:
            return Y_MIN
        if dirty == p_hi:
            return Y_MAX

        lo, hi = Y_MIN, Y_MAX
        y = min(max(_INITIAL_GUESS, lo), hi)

        for _ in range(_MAX_ITER):
            p_y, dp_y = _price_and_deriv(proj, y)
            f = p_y - dirty
            if f == 0:
                return y

            if f > 0:
                lo = y
            else:
                hi = y

            if dp_y == 0:
                y_new = (lo + hi) / 2
            else:
                y_new = y - f / dp_y
                if not (lo < y_new < hi):
                    y_new = (lo + hi) / 2

            if abs(y_new - y) < _CONVERGENCE_TOL or (hi - lo) < _CONVERGENCE_TOL:
                return y_new
            y = y_new

        raise YieldNotFound("did not converge")


def risk_measures(proj: Projection, y: Decimal) -> RiskMeasures:
    if not proj.amounts:
        raise YieldNotFound("no cash flows")
    _validate_yield_input(y)
    with engine_context():
        g = Decimal(proj.base)
        factor = Decimal(1) + y / g
        if factor <= 0:
            raise YieldNotFound(f"Yield {y} makes 1 + y/g <= 0")
        inv_g = Decimal(1) / g
        p = Decimal(0)
        weighted_t = Decimal(0)
        weighted_conv = Decimal(0)
        for a, e, v in zip(proj.amounts, proj.exponents, _discount_factors(proj.exponents, factor)):
            pv = a * v
            t = e / g
            p += pv
            weighted_t += t * pv
            weighted_conv += pv * t * (t + inv_g)

        if p == 0:
            raise YieldNotFound("dirty price is zero")

        mac_dur = weighted_t / p
        mod_dur = mac_dur / factor
        conv = weighted_conv / (p * factor * factor)
        dv01 = mod_dur * p / Decimal(10000)
        elasticity = -mod_dur * y
        return RiskMeasures(
            macaulay_duration=mac_dur,
            modified_duration=mod_dur,
            convexity=conv,
            dv01=dv01,
            price_yield_elasticity=elasticity,
        )


def price_from_yield(
    term: TermSheet, settle: date, y: Decimal, cal: HolidayCalendar
) -> PricingResult:
    if not isinstance(y, Decimal) or not y.is_finite() or y < Y_MIN or y > Y_MAX:
        raise YieldNotFound(f"Yield {y} outside [{Y_MIN}, {Y_MAX}]")

    with engine_context():
        proj = project(term, settle, cal)
        dirty = dirty_price(proj, y)
        clean = dirty - proj.accrued
        risk = risk_measures(proj, y)
        return PricingResult(
            bond_id=term.bond_id,
            settlement_date=settle,
            yield_=y,
            clean_price=clean,
            dirty_price=dirty,
            accrued=proj.accrued,
            risk=risk,
        )


def price_from_clean(
    term: TermSheet, settle: date, clean: Decimal, cal: HolidayCalendar
) -> PricingResult:
    if not isinstance(clean, Decimal) or not clean.is_finite() or clean <= 0:
        raise YieldNotFound(f"Clean price {clean} must be finite and > 0")

    with engine_context():
        proj = project(term, settle, cal)
        dirty = clean + proj.accrued
        y = solve_yield(proj, dirty)
        risk = risk_measures(proj, y)
        return PricingResult(
            bond_id=term.bond_id,
            settlement_date=settle,
            yield_=y,
            clean_price=clean,
            dirty_price=dirty,
            accrued=proj.accrued,
            risk=risk,
        )
