from __future__ import annotations

import random
from datetime import date, timedelta
from decimal import Decimal

from bondengine.domain import DayCount, TermSheet, YieldConvention

_FREQS = (1, 2, 4, 12)
_DAY_COUNTS = tuple(DayCount)
_YIELD_CONVENTIONS = tuple(YieldConvention)
_EX_COUPON_CHOICES = (0, 0, 0, 15)


def generate_term_sheets(n: int, seed: int, as_of: date) -> list[TermSheet]:
    """Generate n deterministic synthetic TermSheets valid and priceable at as_of."""
    rng = random.Random(seed)
    terms: list[TermSheet] = []
    for i in range(n):
        issue_date = as_of - timedelta(days=rng.randint(0, 3650))
        maturity_date = as_of + timedelta(days=rng.randint(30, 30 * 365))
        coupon_rate = Decimal(rng.randint(0, 1500)) / Decimal(10000)
        frequency = rng.choice(_FREQS)
        day_count = rng.choice(_DAY_COUNTS)
        yield_convention = rng.choice(_YIELD_CONVENTIONS)
        end_of_month = rng.random() < 0.5
        ex_coupon_days = rng.choice(_EX_COUPON_CHOICES)
        terms.append(
            TermSheet(
                bond_id=f"SYN{i:06d}",
                issue_date=issue_date,
                maturity_date=maturity_date,
                coupon_rate=coupon_rate,
                frequency=frequency,
                day_count=day_count,
                yield_convention=yield_convention,
                calendar="WEEKEND",
                end_of_month=end_of_month,
                ex_coupon_days=ex_coupon_days,
            )
        )
    return terms
