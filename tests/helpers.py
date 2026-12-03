from decimal import Decimal

from bondengine.precision import engine_context


def D(n: int, d: int) -> Decimal:
    """n/d computed exactly the way the engine does (34 digits, half-even)."""
    with engine_context():
        return Decimal(n) / Decimal(d)


def close(a: Decimal, b: Decimal, tol: Decimal = Decimal("1e-30")) -> bool:
    """For results whose 34th digit can depend on operation order."""
    return abs(a - b) <= tol


def sensitive(p) -> bool:
    """True if the price depends on the yield: some positive flow is not due now."""
    return any(a > 0 and e > 0 for a, e in zip(p.amounts, p.exponents))
