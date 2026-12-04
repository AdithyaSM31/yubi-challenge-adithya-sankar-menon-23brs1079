# Conventions and formulas

This page states exactly what the engine computes. Each formula below is the one the code implements. The section names match the modules in [architecture.md](architecture.md).

All amounts are **per 100 of original face**, and all rates are decimals (`0.0718` means 7.18%). Every calculation runs in 34-digit `Decimal` with half-even rounding.

## 1. Day counts (`daycount.py`)

`yf(start, end)` is the year fraction between two dates. `D(a, b)` is the actual number of days from `a` to `b`.

| Convention | Year fraction |
|---|---|
| `ACT/365F` | `D / 365` |
| `ACT/360` | `D / 360` |
| `ACT/ACT-ISDA` | Split the interval at each 1 January; each piece counts `days / 366` in a leap year and `days / 365` otherwise |
| `ACT/ACT-ICMA` | `D / (f × days in the reference coupon period)` |
| `ACT/ACT-SEBI` | `D / 366` if the coupon period contains 29 February, otherwise `D / 365` |
| `30/360-BOND` | `(360·ΔY + 30·ΔM + d2 − d1) / 360`, with `d1 = min(d1, 30)`, and `d2 = 30` if `d1 = 30` and `d2 = 31` |
| `30E/360` | Same, with `d1 = min(d1, 30)` and `d2 = min(d2, 30)` |

Notes:
- For `ACT/ACT-SEBI`, "contains 29 February" means `period_start ≤ 29 Feb < period_end`.
- For `ACT/ACT-ICMA`, a single short first stub uses the backward quasi-coupon period as its reference period. QuantLib uses a different heuristic in that one case; this is a deliberate choice, pinned by `test_icma_stub_convention_pinned_to_quasi_period`.
- `yf(start, start) = 0` for every convention, and `end < start` is an error.

## 2. Business days (`calendar.py`)

A business day is a day that is neither a weekend day (Saturday or Sunday) nor a listed holiday.

| Convention | Rule |
|---|---|
| `UNADJUSTED` | Keep the date |
| `FOLLOWING` | Next business day |
| `PRECEDING` | Previous business day |
| `MODIFIED_FOLLOWING` | Next business day, unless that crosses into the next month; then the previous business day |

- `WEEKEND` is always available and has no holidays.
- Any `data/calendars/<NAME>.csv` adds a calendar called `<NAME>`. The shipped `IN_SAMPLE.csv` is illustrative only: fixed-date national holidays for 2024–2027.
- Rolling more than 366 days, or past `date.min` or `date.max`, raises `DateOutOfRange`. That becomes a `pricing` rejection, not a crash.

## 3. Coupon schedule (`schedule.py`)

With step `= 12 / f` months, the coupon dates are:

```
d_k = add_months(maturity, −k · step)      for k = 0, 1, 2, ...
```

- Generation stops at the first `d_k ≤ issue_date`; that date is the quasi-coupon date.
- Every date is computed directly from maturity, never by chaining from the previous date. A 31st therefore never drifts to the 30th and then the 28th.
- **End of month:** if `end_of_month` is true and maturity is the last day of its month, every coupon date is the last day of its month.
- **Short first stub:** if the quasi-coupon date is before `issue_date`, the first period runs from `issue_date` to `d_1` and is a short stub. Long first stubs aren't supported.
- **Payment dates:** each accrual end is adjusted with `payment_convention` (default `FOLLOWING`). The final payment uses `maturity_convention` (default `PRECEDING`). Accrual dates stay unadjusted.
- **Coupons:** `coupon_k = notional_k × coupon_rate × yf(accrual_start, accrual_end)`. For ICMA the year fraction uses the reference period above.
- **Amortization:** `[date, amount]` pairs. Each date must be a coupon date, each amount must be positive, and the total must be below 100. Notional drops after each repayment, and maturity repays whatever remains.

## 4. Settlement, accrued interest and ex-coupon (`projection.py`)

**Settlement date**

```
settle = add_business_days(adjust(trade_date, FOLLOWING), settlement_lag)
```

The default `settlement_lag` is 1 (T+1). Settlement must satisfy `issue_date ≤ settle < final payment date`; otherwise `SettlementOutOfRange`.

**Accrued interest** in the current period `[start, end)`:

```
accrued = coupon × yf(start, settle) / yf(start, end)
```

**Ex-coupon**

- The record date is `payment_date − ex_coupon_days` calendar days.
- If `settle ≥ record date`, the buyer doesn't receive the current coupon. That coupon is dropped from the cash flows, and accrued becomes `accrued − coupon`, which is negative.
- Settling inside the final period's ex-coupon window raises `SettlementOutOfRange`.

## 5. Yield conventions (`projection.py`, `pricing/reference.py`)

Both conventions use the same pricing formula:

```
dirty = Σ CF_i · (1 + y/g)^(−e_i)          clean = dirty − accrued
```

| | `STREET` (default; G-sec style) | `XIRR` (corporate style) |
|---|---|---|
| Compounding base `g` | coupon frequency `f` | 1 (annual) |
| Exponent `e_i` | `(i − c) + w` | `D(settle, payment_date_i) / 365` |

For `STREET`, `c` is the current period and `w` is the fraction of it still to run. `w` uses the SIA `E − A` form:

```
w = (yf(start, end) − yf(start, settle)) / yf(ref_start, end)
```

Under `30/360` this is not the same as `yf(settle, end) / yf(start, end)`. The naive form is off by one day when settlement falls on the 31st; QuantLib caught this (see [ai-audit-log.md](ai-audit-log.md)).

For `XIRR`, a fast path applies when every exponent is exactly `days / 365`. The discount factors are then `q^days` with `q = (1 + y)^(−1/365)`. That is one fractional power per bond instead of one per cash flow, which cut a 30-year monthly solve from 381 ms to about 26 ms.

## 6. Risk measures (`pricing/reference.py`)

Let `PV_i = CF_i · (1 + y/g)^(−e_i)`, `t_i = e_i / g` and `P = Σ PV_i`.

| Measure | Formula |
|---|---|
| Macaulay duration | `Σ t_i · PV_i / P` |
| Modified duration | `Macaulay / (1 + y/g)` |
| Convexity | `Σ PV_i · t_i · (t_i + 1/g) / (P · (1 + y/g)²)` |
| DV01 | `modified duration × P / 10,000` (price change for one basis point) |
| Price–yield elasticity | `−modified duration × y` |

The brief asks for "price elasticity of demand". For a bond, the meaningful version is the price elasticity with respect to yield: `ε = (dP/P) / (dy/y)`, the percentage change in dirty price for a 1% relative change in yield.

## 7. Zero curve and z-spread (`pricing/curve.py`)

`curve.csv` holds pillars `(t_years, zero_rate)`, where each rate is continuously compounded.

- **Interpolation:** linear in `r(t) · t` between pillars, which gives piecewise-flat forward rates; flat beyond the first and last pillars.
- **Time:** `t_i = D(settle, payment_date_i) / 365`.
- **Discounting:** `DF_i = exp(−r(t_i) · t_i)`.
- **Z-spread `z`:** the parallel, continuously compounded shift that reprices the bond: `dirty = Σ CF_i · DF_i · exp(−z · t_i)`.

Because the spread enters as `exp(−z · days/365) = q^days`, each Newton step costs one `exp()`. The solve is bracketed in `[−10%, 500%]` with tolerance `1e-28`. A spread that can't be solved leaves `z_spread_bp` blank and counts in `z_spread_failures`; the row is still priced.

## 8. Callable bonds: yield to call and yield to worst (`pricing/workout.py`)

- `call_schedule` holds `[date, price]` pairs.
- Call dates must be coupon dates. They must be strictly increasing and strictly between issue and maturity.
- A call price is a percentage of the **outstanding** principal.

**Redemption at a call.** Projecting to call date `c` at price `K` truncates the schedule at `c`. On that date the holder receives the coupon, any scheduled principal, and `(notional − scheduled principal) × K / 100`.

**Open calls.** A call is open for a settlement date if projecting to it succeeds. A call that has already passed is skipped, and so is a call whose ex-coupon window contains the settlement date.

**Yield to each workout.** For each open call, solve the yield on the truncated projection at the same dirty price; then do the same for maturity.
- A call whose yield would be above 500% is left out: it can never be the minimum, because the maturity yield was solvable.
- A call yield below −10% is a genuine failure: `ytw_pct` is left blank and `ytw_failures` counts it.

**Yield to worst** is the minimum over all workouts, with ties going to the earlier date. `workout_date` reports which date gave it. For a bond with no calls, yield to worst equals yield to maturity.

Yield to worst doesn't value the call option itself. An option-adjusted spread would need a short-rate model such as Hull–White.

QuantLib cross-check: the yield to a call matches QuantLib's yield for a bond that matures on the call date and redeems at the call price, within `1e-10`.

## 9. Output rounding (`io.py`)

Values are rounded once, at write time, half-even. Every internal calculation keeps 34 digits.

| Columns | Decimal places |
|---|---|
| `clean_price`, `dirty_price`, `accrued` | 4 |
| `yield_pct`, `ytw_pct` (in percent) | 4 |
| `macaulay_duration`, `modified_duration`, `convexity`, `dv01`, `price_yield_elasticity` | 6 |
| `z_spread_bp` (in basis points) | 2 |
