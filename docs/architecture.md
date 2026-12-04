# Architecture

This page walks through how a quote becomes a priced row, which module owns each step, and why the engine is built the way it is. For the formulas behind each step, see [conventions.md](conventions.md).

## Data flow

```mermaid
flowchart TD
    TS["termsheets.json"] --> LOAD["io.py: strict loaders"]
    QU["quotes.csv"] --> LOAD
    CV["curve.csv (optional)"] --> LOAD
    CAL["data/calendars/*.csv"] --> LOAD
    LOAD -->|"bad record"| REJ["rejections.csv"]
    LOAD --> VAL["validation.py: field rules"]
    VAL --> SCH["schedule.py: coupon periods"]
    SCH --> PROJ["projection.py: settlement, accrued, cash flows, exponents"]
    PROJ --> REF["pricing/reference.py: 34-digit Decimal price, yield, risk"]
    PROJ --> CUR["pricing/curve.py: z-spread over the zero curve"]
    PROJ --> WRK["pricing/workout.py: yield to each call, yield to worst"]
    PROJ --> BAT["pricing/batch.py: float64 NumPy matrix engine"]
    REF --> PAR{"parity check, 1e-9"}
    BAT --> PAR
    REF --> OUT["results.csv"]
    CUR --> OUT
    WRK --> OUT
    PAR --> REP["report.json"]
```

A `run` goes through these stages:

1. **Load.** `io.py` parses the three input files. JSON floats are parsed straight to `Decimal` (`parse_float=Decimal`), so a coupon of `0.0718` never passes through binary floating point. A bad term sheet or quote becomes one row in `rejections.csv`; the rest of the batch carries on.
2. **Validate.** `validation.py` checks every field: types, ranges, enum values, a tenor of at most 100 years, and the amortization and call schedules. Every message starts with the field name.
3. **Schedule.** `schedule.py` builds the coupon periods backward from maturity, along with notionals, coupons and principal repayments. Amortization and call dates must fall on coupon dates; this is checked here, so an off-grid date is a load-time rejection.
4. **Project.** `projection.py` turns a term sheet and a settlement date into a `Projection`: the remaining cash flows, their discount exponents, the compounding base and the accrued interest. Ex-coupon handling and the `STREET`/`XIRR` split happen here, once, so every pricer downstream shares one definition of a bond.
5. **Price.**
   - `pricing/reference.py` prices from a yield or solves a yield from a price, then computes risk, in 34-digit `Decimal`.
   - `pricing/curve.py` solves a z-spread when `curve.csv` is present.
   - `pricing/workout.py` solves the yield to each open call and to maturity, and reports the minimum.
6. **Check parity.** Every projection is packed into a zero-padded `float64` matrix. `pricing/batch.py` reprices every row and re-solves every yield. The run reports the largest difference from the reference engine and fails (exit 1) if it exceeds `1e-9`.
7. **Write.** `io.py` rounds once, half-even, only at output time. It writes LF line endings, sorted JSON keys and a fixed column order, so two runs produce byte-identical files.

## Modules

| Module | Responsibility | Key names |
|---|---|---|
| `domain.py` | Immutable data types (`frozen=True, slots=True`). All money and rates are `Decimal`. | `TermSheet`, `CouponPeriod`, `Projection`, `PricingResult`, `RiskMeasures`, `WorkoutYield`, `Quote`, `QuoteResult`, `Rejection` |
| `errors.py` | One exception hierarchy, so callers catch `BondEngineError` and nothing else. | `InvalidTermSheet`, `SettlementOutOfRange`, `YieldNotFound`, `SpreadNotFound`, `UnsupportedConvention`, `DateOutOfRange` |
| `precision.py` | The single `Decimal` context: 34 significant digits, `ROUND_HALF_EVEN`. | `engine_context()` |
| `validation.py` | Field-level rules for a `TermSheet`. | `validate_term_sheet` |
| `daycount.py` | Exact year fractions for 7 day-count conventions. | `year_fraction`, `day_count_days` |
| `calendar.py` | Holiday calendars, business-day rolling and adding business days. | `HolidayCalendar`, `WEEKEND_ONLY`, `load_calendars` |
| `schedule.py` | Maturity-anchored coupon schedule, short first stubs, end-of-month, amortization. | `generate_schedule`, `add_months` |
| `projection.py` | Settlement date, accrued interest, ex-coupon, cash flows and exponents, redemption at a call. | `settlement_date`, `project` |
| `pricing/reference.py` | `Decimal` pricer, safeguarded Newton yield solver, analytic risk. | `price_from_clean`, `price_from_yield`, `solve_yield`, `risk_measures` |
| `pricing/batch.py` | Vectorized `float64` pricer, yield solver and risk over a padded matrix. | `build_matrix`, `batch_dirty_price`, `batch_solve_yield`, `batch_risk` |
| `pricing/curve.py` | Zero curve (linear in `r·t`) and continuous z-spread solver. | `ZeroCurve`, `price_from_curve`, `solve_z_spread` |
| `pricing/workout.py` | Yield to each open call and to maturity; yield to worst. | `yields_to_workout`, `yield_to_worst` |
| `io.py` | Strict input loaders and deterministic writers. | `load_term_sheets`, `load_quotes`, `load_curve`, `write_results` |
| `synth.py` | Seeded synthetic portfolio for benchmarks. | `generate_term_sheets` |
| `bench.py` | End-to-end benchmark harness. | `run_benchmark` |
| `cli.py` | `run` and `bench` subcommands, exit codes, console table. | `main` |

## Design decisions

### One formula for every convention

Every bond, whatever its conventions, reduces to the same sum:

```
dirty = Σ CF_i · (1 + y/g)^(−e_i)
```

All the convention-specific work happens once, in `project`: it decides the cash flows `CF_i`, the compounding base `g` and the exponents `e_i`. The reference pricer, the batch engine, the risk measures and yield-to-worst never look at day counts or calendars. As a result, adding a convention touches one module, and the two engines can't disagree about what a bond is.

### Two engines, checked against each other

| | Reference (`Decimal`) | Batch (`float64`) |
|---|---|---|
| Purpose | Source of truth for every number written to `results.csv` | Throughput |
| Precision | 34 significant digits, half-even | IEEE double |
| Yield solver tolerance | `1e-28`, up to 200 iterations | `1e-13`, up to 100 iterations |
| Speed | About 1 ms per yield solve (p50) | 17,000–30,000 yield solves per second; 108,000–264,000 prices per second (measured, see benchmarks) |

The batch engine is never trusted on its own: every `run` and every `bench` recomputes its answers with the reference engine and reports the largest difference. See [benchmarks.md](benchmarks.md).

### Safeguarded Newton solvers

Yield and z-spread are solved by Newton–Raphson inside a bracket: `[-10%, 500%]` for yields and `[-10%, 500%]` for spreads. Every step tightens the bracket. A step that would leave the bracket is replaced by bisection, so the solver converges even where Newton alone would diverge. A price outside the range the bracket can reach is rejected with `YieldNotFound` instead of being forced to an answer.

### Errors are data, not crashes

Each quote is priced inside its own `try`. A `BondEngineError` becomes a `pricing` rejection with the exception name and message; the other rows still price. A whole input file only stops the run (exit 2) when it can't be read at all: a missing file, a bad header, or JSON that isn't an array.

### Determinism

- No clocks, no global random state and no threads in the pricing path.
- Synthetic portfolios use `random.Random(seed)` with a fixed draw order.
- The Docker image sets `PYTHONHASHSEED=0`; Hypothesis runs with `derandomize=True`.
- Output is rounded once, half-even, with LF line endings and sorted JSON keys.

Two runs on the same input produce byte-identical `results.csv`, `rejections.csv` and `report.json`. `test_cli_run_is_deterministic` checks this.

### Immutability

All domain objects are frozen, slotted dataclasses, and every function is pure over them. There is no shared mutable state, so the work could be sharded across processes without locks.

## Reproducibility

| Layer | How it's pinned |
|---|---|
| Base image | `python:3.12-slim` by digest (multi-arch: amd64 and arm64) |
| Package manager | `ghcr.io/astral-sh/uv:0.11.2` by digest |
| Python packages | `uv.lock`, installed with `uv sync --frozen` |
| Test randomness | Hypothesis `ci` profile, `derandomize=True`, 300 examples per property |
| CI actions | `actions/checkout` and `astral-sh/setup-uv` by commit SHA |
