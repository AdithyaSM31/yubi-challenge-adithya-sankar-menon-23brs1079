from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from enum import StrEnum
from typing import Literal


class DayCount(StrEnum):
    ACT_ACT_ICMA = "ACT/ACT-ICMA"
    ACT_ACT_ISDA = "ACT/ACT-ISDA"
    ACT_ACT_SEBI = "ACT/ACT-SEBI"
    ACT_365F = "ACT/365F"
    ACT_360 = "ACT/360"
    THIRTY_360_BOND = "30/360-BOND"
    THIRTY_E_360 = "30E/360"


class BusinessDayConvention(StrEnum):
    UNADJUSTED = "UNADJUSTED"
    FOLLOWING = "FOLLOWING"
    MODIFIED_FOLLOWING = "MODIFIED_FOLLOWING"
    PRECEDING = "PRECEDING"


class YieldConvention(StrEnum):
    STREET = "STREET"  # periodic compounding (G-sec style)
    XIRR = "XIRR"      # annual compounding on ACT/365 time (SEBI corporate style)


@dataclass(frozen=True, slots=True)
class TermSheet:
    """All amounts are per 100 of original face. Rates are decimals (0.0718 = 7.18%)."""
    bond_id: str
    issue_date: date
    maturity_date: date
    coupon_rate: Decimal
    frequency: int  # coupons per year: 1, 2, 4 or 12
    day_count: DayCount
    yield_convention: YieldConvention = YieldConvention.STREET
    payment_convention: BusinessDayConvention = BusinessDayConvention.FOLLOWING
    maturity_convention: BusinessDayConvention = BusinessDayConvention.PRECEDING
    calendar: str = "WEEKEND"
    end_of_month: bool = True
    settlement_lag: int = 1      # business days, T+1
    ex_coupon_days: int = 0      # calendar days before payment date
    amortization: tuple[tuple[date, Decimal], ...] = ()   # (date, principal repaid per 100)
    call_schedule: tuple[tuple[date, Decimal], ...] = ()  # (date, call price per 100)


@dataclass(frozen=True, slots=True)
class CouponPeriod:
    accrual_start: date   # unadjusted
    accrual_end: date     # unadjusted
    payment_date: date    # business-day adjusted
    notional: Decimal     # outstanding during this period
    coupon: Decimal
    principal: Decimal    # principal repaid at payment_date
    ref_start: date       # quasi-coupon date for a short first stub, else accrual_start


@dataclass(frozen=True, slots=True)
class Projection:
    """Remaining cash flows after settlement, ready for dirty = sum(a * (1 + y/base) ** -e)."""
    bond_id: str
    settlement_date: date
    amounts: tuple[Decimal, ...]
    exponents: tuple[Decimal, ...]
    payment_dates: tuple[date, ...]
    base: int
    accrued: Decimal


@dataclass(frozen=True, slots=True)
class RiskMeasures:
    macaulay_duration: Decimal
    modified_duration: Decimal
    convexity: Decimal
    dv01: Decimal
    price_yield_elasticity: Decimal


@dataclass(frozen=True, slots=True)
class PricingResult:
    bond_id: str
    settlement_date: date
    yield_: Decimal
    clean_price: Decimal
    dirty_price: Decimal
    accrued: Decimal
    risk: RiskMeasures


@dataclass(frozen=True, slots=True)
class Quote:
    row_id: str
    bond_id: str
    trade_date: date
    quote_type: Literal["PRICE", "YIELD"]
    value: Decimal


@dataclass(frozen=True, slots=True)
class Rejection:
    record_id: str
    reason: str
    stage: str          # "termsheet" | "quote" | "pricing"


@dataclass(frozen=True, slots=True)
class WorkoutYield:
    workout_date: date
    redemption_price: Decimal
    yield_: Decimal


@dataclass(frozen=True, slots=True)
class QuoteResult:
    row_id: str
    quote_type: str
    result: PricingResult
    z_spread: Decimal | None   # None if there is no curve, or the spread can't be solved
    ytw: WorkoutYield | None = None
