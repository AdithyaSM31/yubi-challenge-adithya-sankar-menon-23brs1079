from decimal import Decimal

from bondengine.precision import engine_context
from bondengine.pricing.reference import is_yield_sensitive as sensitive


def D(n: int, d: int) -> Decimal:
    """n/d computed exactly the way the engine does (34 digits, half-even)."""
    with engine_context():
        return Decimal(n) / Decimal(d)


def close(a: Decimal, b: Decimal, tol: Decimal = Decimal("1e-30")) -> bool:
    """For results whose 34th digit can depend on operation order."""
    return abs(a - b) <= tol
