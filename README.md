# High-Precision Bond Pricing Engine

[![CI](https://github.com/AdithyaSM31/yubi-challenge-adithya-sankar-menon-23brs1079/actions/workflows/ci.yml/badge.svg)](https://github.com/AdithyaSM31/yubi-challenge-adithya-sankar-menon-23brs1079/actions/workflows/ci.yml)
![Python 3.12](https://img.shields.io/badge/python-3.12-blue) ![tests 325](https://img.shields.io/badge/tests-325-brightgreen)

A deterministic pricing engine for fixed-rate and zero-coupon bonds. Its reference engine works in 34-digit `Decimal`, and a vectorized NumPy engine is checked against it on every run.

```sh
docker compose up --build
```

This single command builds the pinned container and runs `scripts/run_all.sh`:
1. Executes the full `pytest` + Hypothesis test suite (`HYPOTHESIS_PROFILE=ci`).
2. Prices the sample portfolio in `data/sample` and verifies batch-vs-reference parity.
3. Runs the 10,000-bond synthetic benchmark and writes `out/benchmark.json`. A warm `docker compose up --build` takes about 40 s; a no-cache build adds about 70 s.

## Contents

- [What it does](#what-it-does)
- [Sample output](#sample-output)
- [Run on your own data](#run-on-your-own-data)
- [Prerequisites](#prerequisites)
- [Outputs](#outputs-out)
- [CLI reference](#cli-reference)
- [Input reference](#input-reference)
- [Rejections](#rejections)
- [Architecture](#architecture)
- [Conventions supported](#conventions-supported)
- [Testing](#testing)
- [Documentation](#documentation)
- [Local development](#local-development)
- [Continuous integration](#continuous-integration)
- [Known limits](#known-limits)
- [FAQ](#faq)

## What it does

For every quote (a clean price or a yield on a given trade date), the engine:

- works out the **settlement date** (T+N business days on the bond's holiday calendar);
- builds the **coupon schedule**: maturity-anchored, end-of-month aware, with short first stubs and amortization;
- computes **accrued interest**, including negative accrued inside an ex-coupon window;
- solves **yield from price** or **price from yield** under the `STREET` (periodic) or `XIRR` (annual, actual/365) convention;
- computes **risk**: Macaulay and modified duration, convexity, DV01 and price–yield elasticity;
- solves the **z-spread** over a zero curve, if `curve.csv` is given;
- for callable bonds, solves the **yield to each call** and reports **yield to worst** with its workout date;
- **reprices everything** in a `float64` NumPy engine and fails the run if the two engines differ by more than `1e-9`.

Bad term sheets and quotes are reported in `rejections.csv` with a reason. They never stop the batch.

## Sample output

`docker compose up --build` prints a table like this (excerpt from the bundled sample):

```
row    bond             type        clean    yield%      ytw%   mod_dur      z_bp
q01    GSEC-718-2033    PRICE    101.2500    6.9395    6.9395  5.094901     -4.40
q07    NCD-895-2029     PRICE    101.8000    8.0285    8.0285  1.957046    104.84
q12    AMORT-920-2030   PRICE     69.8000    9.7391    9.7391  1.295357    267.95
q13    ZCB-2028         PRICE     92.1000    7.9639    7.9639  0.994751    109.89
q18    LEAP-685-2028    PRICE     99.8500    6.9661    6.9661  1.148401     25.69
q28    CALL-860-2031    PRICE    104.0000    7.5401    6.4431  3.583257     61.14
q29    CALL-860-2031    PRICE    101.5000    8.1957    8.1122  3.559874    124.28
q30    CALL-860-2031    PRICE     97.0000    9.4273    9.4273  3.516010    242.37
priced=27 rejected=4 parity: max_price_diff=1.28e-13 max_yield_diff=4.37e-15 OK
```

The three `CALL-860-2031` quotes show yield to worst choosing a different workout date at each price:
- at 104.00 the first call (2028-06-15) is worst;
- at 101.50 the second call (2029-06-15) is worst;
- at 97.00 holding to maturity is worst.

The sample covers 9 bonds:
- a G-sec and an SDL (30/360, semiannual);
- an NCD with an ex-coupon window (ACT/ACT-SEBI, XIRR);
- an amortizing bond, a zero-coupon bond, and a monthly NBFC note;
- a bond maturing on 29 February (ACT/ACT-ICMA, end of month);
- a quarterly note on ACT/360 with modified following;
- a callable bond.

It also includes one deliberately invalid term sheet and three bad quotes, to show rejections.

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
- Works on x86-64 and ARM64 (Apple Silicon): the base images are multi-arch, and `uv.lock` has Linux wheels for both.

## Outputs (`out/`)

### `results.csv`

One row per priced quote. Values are rounded half-even once, at write time.

| Column | Meaning | Units / rounding |
|---|---|---|
| `row_id`, `bond_id` | From the quote | |
| `settlement_date` | Trade date + settlement lag, in business days | ISO date |
| `quote_type` | `PRICE` or `YIELD` | |
| `clean_price` | Price excluding accrued interest | Per 100 of original face, 4 dp |
| `dirty_price` | `clean_price + accrued` | Per 100, 4 dp |
| `accrued` | Accrued interest (negative when ex-coupon) | Per 100, 4 dp |
| `yield_pct` | Yield to maturity under the bond's yield convention | Percent, 4 dp |
| `macaulay_duration` | Present-value-weighted time to cash flows | Years, 6 dp |
| `modified_duration` | `Macaulay / (1 + y/g)` | Years, 6 dp |
| `convexity` | Second-order price sensitivity | Years², 6 dp |
| `dv01` | Price change for a one-basis-point yield change | Per 100, 6 dp |
| `price_yield_elasticity` | `(dP/P) / (dy/y) = −modified duration × y` | 6 dp |
| `z_spread_bp` | Continuous spread over the zero curve (blank if there's no curve, or no solution) | Basis points, 2 dp |
| `ytw_pct` | Yield to worst over open calls and maturity (blank if it can't be solved) | Percent, 4 dp |
| `workout_date` | Date that gives the yield to worst | ISO date |

### `rejections.csv`

Columns `stage`, `record_id`, `reason`. See [Rejections](#rejections).

### `report.json`

| Key | Meaning |
|---|---|
| `input_term_sheets`, `valid_term_sheets`, `rejected_term_sheets` | Term-sheet counts |
| `input_quotes`, `priced_quotes`, `rejected_quotes` | Quote counts |
| `curve_loaded` | Whether `curve.csv` was present |
| `z_spread_failures`, `ytw_failures` | Priced rows whose z-spread or yield to worst couldn't be solved |
| `max_abs_price_diff`, `max_abs_yield_diff` | Largest batch-vs-reference difference |
| `batch_unconverged` | Yield-sensitive rows the batch engine couldn't solve |
| `parity_tolerance`, `parity_ok` | `1e-9`, and whether every check passed |

### `benchmark.json`

Stage timings (`schedule_build_s`, `matrix_build_s`, `batch_price_s`, `batch_yield_s`, `batch_risk_s`), throughput (`bonds_per_s_price`, `bonds_per_s_yield`), reference latency (`reference_p50_us`, `reference_p99_us`), accuracy (`batch_max_yield_err`, `reference_max_yield_diff`, `batch_unsolvable`), size (`n`, `total_cash_flows`, `matrix_shape`) and environment (`python`, `numpy`, `cpu_count`, `platform`). See [docs/benchmarks.md](docs/benchmarks.md).

### Exit Codes

- `0`: Run completed and parity checks passed.
- `1`: Parity check failed (`parity_ok == false` or benchmark error `> 1e-9`).
- `2`: Unusable input file, missing directory, or invalid CLI arguments.

## CLI reference

```
python -m bondengine run   --data DIR --out DIR [--calendars DIR]
python -m bondengine bench --n N [--seed S] --out DIR
```

| Command | Option | Default | Meaning |
|---|---|---|---|
| `run` | `--data` | required | Folder with `termsheets.json`, `quotes.csv` and optional `curve.csv` |
| | `--out` | required | Output folder (created if missing) |
| | `--calendars` | `data/calendars` | Folder of `<NAME>.csv` holiday files |
| `bench` | `--n` | required | Number of synthetic bonds (≥ 1) |
| | `--seed` | `7` | Seed for the portfolio and the yields |
| | `--out` | required | Output folder for `benchmark.json` |

## Input reference

### `termsheets.json`

A JSON array of objects. Unknown fields are rejected, so typos don't pass silently.

| Field | Required | Type | Default | Rule |
|---|---|---|---|---|
| `bond_id` | yes | string | | Non-empty, unique |
| `issue_date` | yes | `YYYY-MM-DD` | | Valid calendar date |
| `maturity_date` | yes | `YYYY-MM-DD` | | After `issue_date`, at most 100 years later |
| `coupon_rate` | yes | number | | In `[0, 1)`, e.g. `0.0718`; `0` for zero-coupon |
| `frequency` | yes | integer | | `1`, `2`, `4` or `12` coupons per year |
| `day_count` | yes | string | | See [Conventions supported](#conventions-supported) |
| `yield_convention` | no | string | `STREET` | `STREET` or `XIRR` |
| `payment_convention` | no | string | `FOLLOWING` | Business-day rule for coupon dates |
| `maturity_convention` | no | string | `PRECEDING` | Business-day rule for the maturity payment |
| `calendar` | no | string | `WEEKEND` | `WEEKEND` or a `<NAME>.csv` in the calendars folder |
| `end_of_month` | no | boolean | `true` | Keep month-end coupon dates at month end |
| `settlement_lag` | no | integer | `1` | Business days from trade to settlement, `0`–`5` |
| `ex_coupon_days` | no | integer | `0` | Calendar days before payment when the bond goes ex-coupon, `0`–`30` |
| `amortization` | no | `[[date, amount], ...]` | `[]` | Dates on coupon dates, strictly increasing; amounts `> 0` per 100 of original face; total `< 100` |
| `call_schedule` | no | `[[date, price], ...]` | `[]` | Dates on coupon dates, strictly increasing, strictly between issue and maturity; price `> 0`, as % of outstanding principal |

Example:

```json
[
  {"bond_id": "CALL-860-2031", "issue_date": "2024-06-15", "maturity_date": "2031-06-15",
   "coupon_rate": 0.086, "frequency": 2, "day_count": "30/360-BOND", "calendar": "IN_SAMPLE",
   "call_schedule": [["2028-06-15", 101], ["2029-06-15", 100.5]]}
]
```

### `quotes.csv`

The header must be exactly `row_id,bond_id,trade_date,quote_type,value`.

| Column | Rule |
|---|---|
| `row_id` | Non-empty, unique |
| `bond_id` | Must match a valid term sheet |
| `trade_date` | `YYYY-MM-DD` |
| `quote_type` | `PRICE` (clean price per 100, `> 0`) or `YIELD` (a decimal, e.g. `0.0695` for 6.95%, in `[-0.10, 5]`) |
| `value` | A finite decimal |

### `curve.csv` (optional)

The header must be exactly `t_years,zero_rate`. Times are in years, `> 0` and strictly increasing; rates are continuously compounded decimals. Between pillars the curve is linear in `r·t`; beyond the ends it is flat. If this file is invalid, the whole run stops with exit 2.

### `data/calendars/<NAME>.csv`

One holiday per line, with header `date,description`. Lines starting with `#` and blank lines are ignored. The file name is the calendar name. `WEEKEND` is built in and reserved.

## Rejections

Each rejection has a `stage` that says where it was caught.

| Stage | Caught while | Examples of `reason` |
|---|---|---|
| `termsheet` | Loading `termsheets.json` | `day_count: must be one of ...`; `maturity_date: tenor must be <= 100 years ...`; `call_schedule: date ... does not match any coupon accrual_end date`; `unknown field(s): ...`; `bond_id: duplicate ...` |
| `quote` | Loading `quotes.csv` | `bond_id: unknown bond ...`; `value: invalid decimal ...`; `trade_date: must be ISO YYYY-MM-DD ...`; `row_id: duplicate ...` |
| `pricing` | Pricing a valid quote | `SettlementOutOfRange: ...` (settles after the final payment, or inside the final ex-coupon window); `YieldNotFound: ...` (price not reachable for any yield in `[-10%, 500%]`); `DateOutOfRange: ...` |

A z-spread or yield to worst that can't be solved isn't a rejection. The row is still priced, the column is left blank, and `report.json` counts it.

## Architecture

```mermaid
flowchart LR
    Inputs["termsheets.json / quotes.csv / curve.csv"] --> IO["io.py"]
    IO --> Val["validation.py"]
    Val --> Sched["schedule.py"]
    Sched --> Proj["projection.py"]
    Proj --> Ref["pricing/reference.py (Decimal)"]
    Proj --> Batch["pricing/batch.py (NumPy)"]
    Proj --> Curve["pricing/curve.py (z-spread)"]
    Proj --> Work["pricing/workout.py (yield to worst)"]
    Ref --> Parity["Parity Check"]
    Batch --> Parity
    Ref --> Out["out/ (results, rejections, report)"]
    Curve --> Out
    Work --> Out
    Parity --> Out
```

Every convention reduces to one formula, `dirty = Σ CF_i (1 + y/g)^(−e_i)`. Only `projection.py` knows about day counts, calendars and ex-coupon rules; every pricer works from its output. See [docs/architecture.md](docs/architecture.md) for the full walk-through and design decisions.

### Modules (`src/bondengine/`)

- `domain.py`: Frozen `slots=True` dataclasses and `StrEnum` conventions using `Decimal` for all money and rates.
- `errors.py`: `BondEngineError` hierarchy (`InvalidTermSheet`, `SettlementOutOfRange`, `YieldNotFound`, `SpreadNotFound`, `UnsupportedConvention`, `DateOutOfRange`).
- `precision.py`: Shared 34-digit (`ROUND_HALF_EVEN`) `engine_context()`.
- `validation.py`: Boundary validation for `TermSheet` fields, types, finiteness, 100-year tenor, and schedule tuples.
- `daycount.py`: Exact `Decimal` year fractions for all 7 day-count conventions.
- `calendar.py`: `HolidayCalendar`, `WEEKEND_ONLY`, business-day rolling (`_roll`, `add_business_days`), and CSV loader.
- `schedule.py`: Maturity-anchored backward schedule generation with EOM preservation, short first stubs, and amortization.
- `projection.py`: T+N settlement date calculation, accrued interest, ex-coupon window handling, cash-flow discounting exponents, and redemption at a call date.
- `pricing/reference.py`: 34-digit `Decimal` pricer, safeguarded Newton-Raphson yield solver, and analytical risk measures.
- `pricing/batch.py`: Zero-padded `float64` `CashflowMatrix` with vectorized pricer, active-row Newton solver, and risk measures.
- `pricing/curve.py`: Log-linear `ZeroCurve` interpolation and continuously-compounded z-spread solver.
- `pricing/workout.py`: Yield-to-call and yield-to-worst solver across open call dates and maturity.
- `io.py`: Strict JSON/CSV loaders (`parse_float=Decimal`, `parse_constant=Decimal`) and `ROUND_HALF_EVEN` LF writers.
- `synth.py`: Deterministic synthetic portfolio generator (`random.Random(seed)`).
- `bench.py`: End-to-end 10,000-bond benchmark harness with `p50`/`p99` reference latency sampling.
- `cli.py`: `run` and `bench` CLI subcommands.

## Conventions Supported

| Category | Supported Values |
|---|---|
| Day Count | `ACT/ACT-ICMA`, `ACT/ACT-ISDA`, `ACT/ACT-SEBI`, `ACT/365F`, `ACT/360`, `30/360-BOND`, `30E/360` |
| Business Day | `UNADJUSTED`, `FOLLOWING`, `MODIFIED_FOLLOWING`, `PRECEDING` |
| Yield | `STREET` (periodic), `XIRR` (annual on ACT/365F) |
| Frequency | `1` (annual), `2` (semiannual), `4` (quarterly), `12` (monthly) |

The exact formula behind each one is in [docs/conventions.md](docs/conventions.md).

## Testing

- **325 tests**, including 23 Hypothesis property tests at 300 examples each in the `ci` profile.
- **QuantLib 1.44 cross-checks** on price, accrued, duration, convexity, yield and yield to call.
- **Invariants checked on every generated bond:**
  - yield → price → yield round-trips within `1e-20`;
  - price is strictly decreasing in yield;
  - `clean + accrued = dirty`;
  - accrued stays within its bounds;
  - schedules conserve principal;
  - batch matches reference within `1e-9`;
  - yield to worst never exceeds yield to maturity.

The full list, with the test that pins each item, is in [docs/testing.md](docs/testing.md).

## Documentation

| Document | Contents |
|---|---|
| [SUBMISSION.md](SUBMISSION.md) | The 800-word technical write-up |
| [docs/architecture.md](docs/architecture.md) | Data flow, module map, design decisions, reproducibility |
| [docs/conventions.md](docs/conventions.md) | Every formula: day counts, schedules, settlement, accrued, yields, risk, z-spread, yield to worst |
| [docs/testing.md](docs/testing.md) | Invariants, QuantLib tolerances, edge cases, test inventory |
| [docs/benchmarks.md](docs/benchmarks.md) | Method, environment, results at 10,000 and 100,000 bonds, bottlenecks |
| [docs/ai-audit-log.md](docs/ai-audit-log.md) | Mistakes made with AI assistance, how each was caught, and the fix |
| [docs/plans/2026-12-03-bond-pricing-engine.md](docs/plans/2026-12-03-bond-pricing-engine.md) | The original implementation plan and design notes |

## Local Development

```sh
uv sync
uv run pytest
uv run python -m bondengine run --data data/sample --out out
uv run python -m bondengine bench --n 10000 --seed 7 --out out
```

`uv sync` installs exactly the versions in `uv.lock`. Python 3.12 is pinned in `.python-version`.

## Continuous integration

`.github/workflows/ci.yml` runs on every push and pull request:
- the test suite under the `ci` Hypothesis profile;
- the exact `docker compose up --build` that evaluators run.

The third-party actions are pinned by commit SHA.

## Known Limits

- No long first stubs or odd last periods (short first stubs are supported).
- Fixed-rate and zero-coupon bonds only; no floating-rate or inflation-linked coupons.
- Calls fall on coupon dates only, call prices are % of outstanding principal, a call inside its ex-coupon window is skipped, and yield-to-worst is not an option-adjusted spread (there's no rate model).
- `data/calendars/IN_SAMPLE.csv` is an illustrative fixed-date holiday calendar covering 2024–2027 only.
- All prices and amortization amounts are per 100 of original face value.
- Single-period `ACT/ACT-ICMA` short stubs use the backward quasi-coupon period (`ref_start`), which intentionally differs from QuantLib's heuristic and is pinned by tests.
- Yield to worst rebuilds the schedule for each call, so a bond with hundreds of calls takes seconds per quote; bonds with a few calls take milliseconds.

## FAQ

**Why two engines?** `Decimal` gives exact, reproducible prices, which matters when an engine must match a counterparty to the paisa. NumPy gives throughput. Running both on every row and failing on any difference above `1e-9` means the fast path is never trusted blindly.

**Why does a quote get rejected instead of an approximate answer?** If no yield in `[−10%, 500%]` reproduces a price, any number the engine returned would be wrong. The row goes to `rejections.csv` with the reachable price range in the reason.

**How do I check the parity myself?** Look at `max_abs_price_diff`, `max_abs_yield_diff` and `parity_ok` in `out/report.json`, or `reference_max_yield_diff` in `out/benchmark.json`.

**Is the output deterministic?** Yes. Two runs on the same input produce byte-identical files, and `test_cli_run_is_deterministic` checks this.
