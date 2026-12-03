import os
from datetime import date
from decimal import Decimal

import pytest
from hypothesis import HealthCheck, settings

from bondengine.domain import DayCount, TermSheet, YieldConvention
from bondengine.precision import engine_context

settings.register_profile("dev", max_examples=100, deadline=None, derandomize=True,
                          suppress_health_check=[HealthCheck.too_slow])
settings.register_profile("ci", max_examples=300, deadline=None, derandomize=True,
                          suppress_health_check=[HealthCheck.too_slow])
settings.load_profile(os.environ.get("HYPOTHESIS_PROFILE", "dev"))


@pytest.fixture(autouse=True)
def _decimal_context():
    with engine_context():
        yield


@pytest.fixture
def gs2033() -> TermSheet:
    """G-sec-like baseline: 7.18% semi-annual, 30/360, 10 years."""
    return TermSheet(
        bond_id="GS2033",
        issue_date=date(2023, 7, 24),
        maturity_date=date(2033, 7, 24),
        coupon_rate=Decimal("0.0718"),
        frequency=2,
        day_count=DayCount.THIRTY_360_BOND,
    )


def make(issue, maturity, f, c="0.07", dc=DayCount.THIRTY_360_BOND, eom=True,
         yc=YieldConvention.STREET, ex_coupon_days=0, amortization=(), calendar="WEEKEND",
         settlement_lag=1, bond_id="T") -> TermSheet:
    """Build a valid TermSheet with sensible defaults; tests override only what they test."""
    return TermSheet(
        bond_id=bond_id, issue_date=issue, maturity_date=maturity,
        coupon_rate=Decimal(c), frequency=f, day_count=dc, yield_convention=yc,
        calendar=calendar, end_of_month=eom, settlement_lag=settlement_lag,
        ex_coupon_days=ex_coupon_days, amortization=tuple(amortization),
    )
