# High-Precision Bond Pricing Engine

```sh
docker compose up --build
```

This single command builds the pinned container and runs `scripts/run_all.sh`:
1. Executes the full `pytest` + Hypothesis test suite (`HYPOTHESIS_PROFILE=ci`).
2. Prices the sample portfolio in `data/sample` and verifies batch-vs-reference parity.
3. Runs the 10,000-bond synthetic benchmark and writes `out/benchmark.json`. A warm `docker compose up --build` takes about 40 s; a no-cache build adds about 70 s.

## Run on your own data

Put `termsheets.json`, `quotes.csv` and optionally `curve.csv` (formats below) in a folder such as `mydata/`, then run (bash or PowerShell):

```sh
docker compose run --build --rm -v "${PWD}/mydata:/data:ro" engine uv run --frozen --no-sync python -m bondengine run --data /data --out out
```

Results go to `out/`. Term sheets can use the `WEEKEND` or `IN_SAMPLE` calendar. For other calendars, add `mydata/calendars/<NAME>.csv` (copy `IN_SAMPLE.csv` there too if you use it) and append `--calendars /data/calendars`.

Stress run at any size (100,000 bonds took 78 s in Docker):

```sh
docker compose run --build --rm engine uv run --frozen --no-sync python -m bondengine bench --n 100000 --seed 7 --out out
```

## Prerequisites

- **Docker** with **Docker Compose v2**. Nothing else is required on the host.

## Outputs (`out/`)

- `results.csv`: One row per priced quote with columns `row_id`, `bond_id`, `settlement_date`, `quote_type`, `clean_price`, `dirty_price`, `accrued`, `yield_pct`, `macaulay_duration`, `modified_duration`, `convexity`, `dv01`, `price_yield_elasticity`, `z_spread_bp`, `ytw_pct`, `workout_date`.
- `rejections.csv`: Per-record rejections with columns `stage` (`termsheet`, `quote`, `pricing`), `record_id`, `reason`.
- `report.json`: Run summary including counts, `ytw_failures`, `curve_loaded`, `max_abs_price_diff`, `max_abs_yield_diff`, `batch_unconverged`, `parity_tolerance` (`1e-9`), and `parity_ok`.
- `benchmark.json`: Stage timings, throughput (`bonds_per_s_price`, `bonds_per_s_yield`), reference `p50`/`p99` latency, and parity metrics for `n=10000`.

### Exit Codes

- `0`: Run completed and parity checks passed.
- `1`: Parity check failed (`parity_ok == false` or benchmark error `> 1e-9`).
- `2`: Unusable input file, missing directory, or invalid CLI arguments.

## Architecture

```mermaid
flowchart LR
    Inputs["termsheets.json / quotes.csv / curve.csv"] --> IO["io.py"]
    IO --> Val["validation.py"]
    Val --> Sched["schedule.py"]
    Sched --> Proj["projection.py"]
    Proj --> Ref["pricing/reference.py (Decimal)"]
    Proj --> Batch["pricing/batch.py (NumPy)"]
    Ref --> Parity["Parity Check"]
    Batch --> Parity
    Parity --> Out["out/ (results, rejections, report)"]
```

### Modules (`src/bondengine/`)

- `domain.py`: Frozen `slots=True` dataclasses and `StrEnum` conventions using `Decimal` for all money and rates.
- `errors.py`: `BondEngineError` hierarchy (`InvalidTermSheet`, `SettlementOutOfRange`, `YieldNotFound`, `SpreadNotFound`, `UnsupportedConvention`, `DateOutOfRange`).
- `precision.py`: Shared 34-digit (`ROUND_HALF_EVEN`) `engine_context()`.
- `validation.py`: Boundary validation for `TermSheet` fields, types, finiteness, 100-year tenor, and schedule tuples.
- `daycount.py`: Exact `Decimal` year fractions for all 7 day-count conventions.
- `calendar.py`: `HolidayCalendar`, `WEEKEND_ONLY`, business-day rolling (`_roll`, `add_business_days`), and CSV loader.
- `schedule.py`: Maturity-anchored backward schedule generation with EOM preservation, short first stubs, and amortization.
- `projection.py`: T+N settlement date calculation, accrued interest, ex-coupon window handling, and cash-flow discounting exponents.
- `pricing/reference.py`: 34-digit `Decimal` pricer, safeguarded Newton-Raphson yield solver, and analytical risk measures.
- `pricing/batch.py`: Zero-padded `float64` `CashflowMatrix` with vectorized pricer, active-row Newton solver, and risk measures.
- `pricing/curve.py`: Log-linear `ZeroCurve` interpolation and continuously-compounded z-spread solver.
- `pricing/workout.py`: Yield-to-call and yield-to-worst solver across open call dates and maturity.
- `io.py`: Strict JSON/CSV loaders (`parse_float=Decimal`, `parse_constant=Decimal`) and `ROUND_HALF_EVEN` LF writers.
- `synth.py`: Deterministic synthetic portfolio generator (`random.Random(seed)`).
- `bench.py`: End-to-end 10,000-bond benchmark harness with `p50`/`p99` reference latency sampling.
- `cli.py`: `run` and `bench` CLI subcommands.

## Input Formats

- `termsheets.json`: JSON array of objects. Required: `bond_id`, `issue_date` (`YYYY-MM-DD`), `maturity_date` (`YYYY-MM-DD`), `coupon_rate` (number in `[0, 1)`), `frequency` (`1|2|4|12`), `day_count`. Optional: `yield_convention`, `payment_convention`, `maturity_convention`, `calendar`, `end_of_month`, `settlement_lag`, `ex_coupon_days`, `amortization` (`[[date, amount], ...]`), `call_schedule` (`[[date, price], ...]`).
- `quotes.csv`: Header `row_id,bond_id,trade_date,quote_type,value` (`quote_type` is `PRICE` or `YIELD`).
- `curve.csv` (optional): Header `t_years,zero_rate` with strictly increasing `t_years > 0`.
- `data/calendars/*.csv`: One CSV per calendar named `<CALENDAR>.csv` with `#` comment support and header `date,description`.

## Conventions Supported

| Category | Supported Values |
|---|---|
| Day Count | `ACT/ACT-ICMA`, `ACT/ACT-ISDA`, `ACT/ACT-SEBI`, `ACT/365F`, `ACT/360`, `30/360-BOND`, `30E/360` |
| Business Day | `UNADJUSTED`, `FOLLOWING`, `MODIFIED_FOLLOWING`, `PRECEDING` |
| Yield | `STREET` (periodic), `XIRR` (annual on ACT/365F) |
| Frequency | `1` (annual), `2` (semiannual), `4` (quarterly), `12` (monthly) |

See [docs/plans/2026-12-03-bond-pricing-engine.md](docs/plans/2026-12-03-bond-pricing-engine.md) for the full design decisions and convention notes.

## Local Development

```sh
uv sync
uv run pytest
uv run python -m bondengine run --data data/sample --out out
uv run python -m bondengine bench --n 10000 --seed 7 --out out
```

## Known Limits

- No long first stubs or odd last periods (short first stubs are supported).
- Fixed-rate and zero-coupon bonds only; no floating-rate or inflation-linked coupons.
- Calls fall on coupon dates only, call prices are % of outstanding principal, a call inside its ex-coupon window is skipped, and yield-to-worst is not an option-adjusted spread (there's no rate model).
- `data/calendars/IN_SAMPLE.csv` is an illustrative fixed-date holiday calendar covering 2024–2027 only.
- All prices and amortization amounts are per 100 of original face value.
- Single-period `ACT/ACT-ICMA` short stubs use the backward quasi-coupon period (`ref_start`), which intentionally differs from QuantLib's heuristic and is pinned by tests.
