import os
from datetime import date
from decimal import Decimal

import pytest
from hypothesis import settings

from bondengine.domain import DayCount, TermSheet
from bondengine.precision import engine_context

settings.register_profile("dev", max_examples=100, deadline=None, derandomize=True)
settings.register_profile("ci", max_examples=300, deadline=None, derandomize=True)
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
