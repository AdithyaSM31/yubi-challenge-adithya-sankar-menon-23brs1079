# Benchmarks

`bondengine bench` measures the whole pipeline on a seeded synthetic portfolio and writes every measurement to `out/benchmark.json`. `docker compose up --build` runs it at `n = 10,000`.

## How the benchmark works (`bench.py`)

1. **Portfolio.** `synth.generate_term_sheets(n, seed, as_of=2026-12-04)` uses `random.Random(seed)` with a fixed draw order. Each bond draws:

   | Field | Distribution |
   |---|---|
   | Issue date | as-of date minus `U[0, 3650]` days |
   | Maturity | as-of date plus `U[30, 10950]` days, so up to 30 years |
   | Coupon | `U[0, 15%]` in basis-point steps |
   | Frequency, day count, yield convention | Uniform over all supported values |
   | `end_of_month` | True with probability 0.5 |
   | `ex_coupon_days` | 15 with probability 0.25, otherwise 0 |

   Every convention therefore appears, including stubs, leap periods and ex-coupon windows.
2. **Projection.** Each bond is projected to settle on the as-of date, using `Decimal`. This stage is timed as `schedule_build_s`.
3. **Matrix.** The projections are packed into a zero-padded `float64` matrix of shape `(N, M)` (`matrix_build_s`).
4. **Batch engine.** Yields are drawn from `U[0, 15%]` (NumPy `default_rng(seed)`). The benchmark then times:
   - `batch_price_s`: price every bond at its yield;
   - `batch_yield_s`: solve every yield back from those prices;
   - `batch_risk_s`: compute all risk measures.
5. **Accuracy.**
   - `batch_max_yield_err`: the largest batch round-trip yield error.
   - `reference_max_yield_diff`: the first 200 converged rows are re-solved by the 34-digit reference engine, and this is the largest gap between it and the batch yields.
   - `reference_p50_us` and `reference_p99_us`: latency percentiles of those reference solves.
6. **Exit code.** `bench` exits with 1 if either accuracy figure exceeds `1e-9`.

Timings use `time.perf_counter()` and are single-threaded.

## Environment

| Parameter | Value |
|---|---|
| Container | `python:3.12-slim` (pinned digest), Python 3.12.16, NumPy 2.5.5 |
| Host | Docker Desktop on WSL2 (Linux 6.6, x86_64), Windows 11, 10 logical CPUs |
| Threads | 1 (no multiprocessing; NumPy calls are vectorized) |
| Seed | 7 |

## Results at n = 10,000

This is the run quoted in `SUBMISSION.md`:

| Metric | Value |
|---|---|
| Cash flows | 701,972, in a 10,000 × 360 matrix |
| Batch pricing | 142,715 bonds/s (0.070 s) |
| Batch yield solve | 18,910 bonds/s (0.529 s) |
| Batch risk | 0.086 s |
| Batch round-trip yield error (max) | 2.60e-15 |
| Rows that failed to solve | 0 |
| Reference yield solve | p50 1.60 ms, p99 17.87 ms |
| Batch vs reference yield (max) | 1.30e-15 |
| Schedule and projection build | 9.77 s |

The accuracy figures are identical on every run. Throughput depends on the machine: later runs of the same commit on the same host gave 108,000–264,000 bonds/s for pricing, 27,000–30,000 bonds/s for yield solves, and reference p50 0.94–1.03 ms.

## Stress run at n = 100,000

```sh
docker compose run --build --rm engine uv run --frozen --no-sync python -m bondengine bench --n 100000 --seed 7 --out out
```

| Metric | Value |
|---|---|
| Wall-clock time in Docker | 78 s |
| Schedule and projection build | 61.8 s |
| Batch pricing | 217,803 bonds/s |
| Batch yield solve | 17,680 bonds/s |
| Reference p50 / p99 | 1.06 ms / 11.7 ms |
| Batch round-trip yield error (max) | 2.69e-15 |

## Where the time goes

Building schedules and projections in Python `Decimal` is about 80–85% of the run. The NumPy kernels finish 10,000 bonds in well under a second. Profiling puts about 92% of projection time in `generate_schedule`, spread across `add_months`, `year_fraction` and calendar rolls, with no single hotspot.

The padded matrix is the other cost: 702,000 real cash flows occupy a 3.6 million-cell matrix, so about 80% of the slots are padding.

At 10× scale the remedies are, in order of payoff:

1. **Cache schedules by term sheet.** A schedule doesn't depend on settlement, so each bond's schedule is built once per portfolio rather than once per quote.
2. **Shard projection building across processes.** Every function is pure and every object immutable, so the work needs no locks.
3. **Bucket bonds by tenor** before building matrices, to cut the padding.
4. **Move schedule generation** to Numba or Rust.
5. **Stream Arrow or Parquet I/O** instead of CSV.

## Optimizations already made

| Change | Effect |
|---|---|
| Unit-spaced exponents (`STREET`) use one fractional power per bond, then repeated multiplication | 83× faster discounting |
| `XIRR` exponents that are exactly `days/365` use `q^days` with `q = (1+y)^(−1/365)` | 30-year monthly solve: 381 ms → about 26 ms |
| The batch Newton solver iterates only rows that haven't converged | Converged rows drop out of every later iteration |
| Z-spread enters as `q^days` with `q = exp(−z/365)` | One `exp()` per Newton step |

## Reproduce

```sh
docker compose up --build                       # n = 10,000, writes out/benchmark.json
uv run python -m bondengine bench --n 10000 --seed 7 --out out
```
