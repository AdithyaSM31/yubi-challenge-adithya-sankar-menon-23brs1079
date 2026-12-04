**Submission Header:** Problem 1 – High-Precision Bond Pricing Engine
**Candidate Name:** Adithya Sankar Menon
**Institution & Roll Identifier:** VIT Chennai | 23BRS1079
**GitHub Repository Link:** https://github.com/AdithyaSM31/yubi-challenge-adithya-sankar-menon-23brs1079
**Target Commit Hash:** `e4aff30f7e67d96baa9e8a150ae0ca9e807d8aa9`

## 1. Problem Definition

The engine provides deterministic fixed-income pricing, yield solving, risk analytics, and z-spread calculation for fixed-rate and zero-coupon Indian bonds (G-secs, SDLs, NCDs, amortizing structures) across mixed conventions. We interpret "price elasticity of demand" as price elasticity with respect to yield: $\varepsilon = (dP/P)/(dy/y) = -D^* \cdot y$, the percentage change in dirty price per 1% relative yield change.

## 2. Solution Approach with usecase

1. Put `termsheets.json`, `quotes.csv` and an optional `curve.csv` in a folder.
2. Run `docker compose up --build` (bundled sample) or the README's `docker compose run` command (any mounted folder).
3. Read `results.csv` (prices, yields, risk, z-spread, yield-to-worst), `rejections.csv` and `report.json`.

Trade-offs:
- **Dual-engine parity**: a 34-digit `Decimal` reference engine is the mathematical source of truth, while a vectorized `float64` NumPy engine provides throughput; every `run` and `bench` verifies parity to `1e-9`.
- **Per-row isolation**: invalid rows go to `rejections.csv` instead of aborting the batch.

## 3. User Interface Design

The CLI (`bondengine`) is built for batch pipelines and CI scheduling, exposing `run` (portfolio pricing and parity check) and `bench` (throughput benchmark). `run` prints a fixed-width table (`row`, `bond`, `type`, `clean`, `yield%`, `mod_dur`, `z_bp`) and a parity line. Exit codes (`0` OK, `1` parity failure, `2` unusable input) support automated orchestration.

## 4. System Architecture & Technical Approach

Every convention reduces to $P = \sum_i \text{CF}_i (1 + y/g)^{-e_i}$. Under `STREET`, $g = f$ and $e_i = (k - 1) + w$ via SIA $E - A$; under `XIRR`, $g = 1$ and $e_i = \text{days}_i / 365$ to the adjusted payment date. `solve_yield` uses safeguarded Newton-Raphson with bisection fallback on $[-10\%, 500\%]$, rejecting unreachable prices with `YieldNotFound`. Domain models are frozen `slots=True` dataclasses; schedules step backward from `maturity_date` without chaining so month-ends never drift. The batch engine packs flows into a zero-padded $N \times M$ `float64` `CashflowMatrix` and slices active rows as they converge. `ZeroCurve` interpolates linearly in $r \cdot t$ (piecewise-flat forwards) and solves z-spreads with one `exp()` per Newton step. Yield-to-worst re-prices each open call as a bond redeemed on that coupon date at its call price, then takes the minimum with yield to maturity.

## 5. Invariants, Concurrency & Edge Conditions

Hypothesis property tests verify core invariants across thousands of generated bonds: price strictly decreases with yield, `yield -> price -> yield` round-trips to `1e-20`, `clean + accrued = dirty`, accrued stays bounded (including negative ex-coupon accrued), schedules are contiguous and conserve principal, and batch matches reference to `1e-9`. Determinism is enforced by avoiding clocks, global RNGs, and threads, with `PYTHONHASHSEED=0` and `derandomize=True`. Pure functions over immutable data and `localcontext`-scoped `Decimal` precision allow lock-free process sharding. Tested edge cases include 29 February and month-end maturities, short first stubs, holiday/coupon-date settlements, final ex-coupon windows, yield-insensitive 30/360 bonds, year-9999 date bounds, and malformed JSON/CSV rows.

## 6. Empirical Benchmarks & Performance Metrics

Measured inside Docker Desktop (WSL2, 10 CPUs, Python 3.12.16, NumPy 2.5.5, single-threaded) on 10,000 synthetic bonds (`seed=7`, `701,972` cash flows):
- **Batch engine**: pricing `142,715 bonds/s` (`0.070 s`), yield solve `18,910 bonds/s` (`0.529 s`), risk `0.086 s`, max round-trip yield error `2.60e-15`, zero unsolvable rows.
- **Reference engine**: yield solve `p50 = 1.60 ms`, `p99 = 17.87 ms`, max batch-vs-reference yield diff `1.30e-15`.
- **Optimizations**: single fractional power per unit-spaced bond (`83x` discounting speedup) and `q ** days` XIRR fast path (`381 ms` to `~26 ms` on 30-year monthly solves).
- **QuantLib 1.44 parity**: regular `ACT/ACT-ICMA` and `30/360-BOND` clean prices, accrued, duration, convexity, and yields match within `1e-6` to `1e-10`.

## 7. Trade-Off Analysis & Scalability Limits

In the 10,000-bond Docker benchmark, Python `Decimal` schedule/projection construction takes `9.77 s` (~85% of compute time), while NumPy pricing/solving/risk takes `0.68 s` total. At `10x` scale (100,000 bonds), single-core schedule generation would take ~98 s, and the padded `(N, 360)` matrix wastes ~80% of slots (`702k` active of `3.6M` cells). Concrete remedies: cache schedules by term-sheet hash (they do not depend on settlement), shard schedule construction across processes, bucket batches by tenor to reduce padding, port schedule generation to Rust/Numba, and stream Arrow/Parquet I/O.

## 8. AI Assistance Audit Log

AI coding assistants (Claude / Gemini) were used for scaffolding, test generation, and optimization prototyping, with every module verified by Hypothesis invariants and QuantLib cross-checks. One concrete bug caught during verification: `projection.py` initially computed the `STREET` fractional exponent `w` directly as `yf(settle, end_c) / yf(ref_start_c, end_c)`. Under `30/360-BOND`, `yf` is not additive when `settle` falls on the 31st, causing a 1-day error (`45/180` vs `44/180`). A QuantLib cross-check caught it; we switched to the SIA `E - A` formula and pinned `test_30_360_settle_on_31st_uses_e_minus_a`. Full entries are in [docs/ai-audit-log.md](docs/ai-audit-log.md).
