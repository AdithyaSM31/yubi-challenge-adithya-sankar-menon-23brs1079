# Testing and invariants

There are 325 automated tests, all run by `docker compose up --build` before any pricing happens. A failing test stops the run.

- **Property-based tests:** 23 tests generate random bonds with [Hypothesis](https://hypothesis.readthedocs.io/). Under the `ci` profile, each checks 300 examples.
- **QuantLib cross-checks:** QuantLib 1.44 independently checks prices, accrued interest, risk, yields and yields to call.

## How to run

```sh
docker compose up --build                                   # everything, as evaluators run it
uv run pytest -q                                            # local, dev profile (100 examples per property)
HYPOTHESIS_PROFILE=ci uv run pytest -q                      # local, CI profile (300 examples per property)
uv run pytest -q tests/test_invariants.py                   # one file
uv run pytest -q tests/test_workout.py::test_yield_to_worst_invariants --hypothesis-show-statistics
```

Both Hypothesis profiles use `derandomize=True`, so a failure reproduces exactly on every machine.

## Core invariants

These properties hold for every generated bond: every day count, frequency, yield convention, end-of-month setting, short stub, ex-coupon window and amortization schedule.

| Invariant | Test |
|---|---|
| Yield → price → yield round-trips within `1e-20` | `test_invariants.py::test_yield_price_round_trip` |
| Price is strictly decreasing in yield | `test_invariants.py::test_price_strictly_decreasing_in_yield` |
| `clean + accrued = dirty` exactly | `test_invariants.py::test_clean_plus_accrued_equals_dirty` |
| `0 ≤ accrued ≤ coupon`; when ex-coupon, `−coupon ≤ accrued ≤ 0` | `test_invariants.py::test_accrued_bounds` |
| Convexity > 0, modified duration > 0, Macaulay duration between the first and last cash-flow times | `test_invariants.py::test_risk_signs_and_duration_bounds` |
| Schedule is contiguous from issue to maturity, payment dates are business days, principal sums to exactly 100, notional steps down by each repayment | `test_invariants.py::test_schedule_contiguous_complete_and_conserves_principal` |
| Pricing twice gives identical results | `test_invariants.py::test_deterministic` |
| A bond whose yield equals its coupon prices at par on its issue date | `test_invariants.py::test_coupon_equals_yield_prices_at_par_on_issue` |
| Batch (`float64`) matches reference (`Decimal`): price within `1e-9`, yield within `1e-10`, every risk measure within `1e-8` | `test_batch.py::test_batch_price_and_yield_match_reference`, `test_batch_risk_matches_reference` |
| Batch reruns are bit-identical | `test_batch.py::test_batch_is_bit_identical_on_rerun` |
| Z-spread round-trips; price is strictly decreasing in spread; z-spread over a flat curve at the bond's yield is zero | `test_curve.py` |
| Yield to worst is the minimum over all workouts, never above yield to maturity, and each call yield reprices its truncated bond within `1e-20` | `test_workout.py::test_yield_to_worst_invariants` |
| The whole run is byte-for-byte deterministic | `test_cli.py::test_cli_run_is_deterministic` |

## Independent cross-checks against QuantLib 1.44

`tests/test_quantlib_parity.py` builds the same bond in QuantLib for regular `ACT/ACT-ICMA` and `30/360-BOND` bonds and compares:

| Quantity | Tolerance |
|---|---|
| Clean price | `1e-8` |
| Accrued interest | `1e-10` |
| Modified duration | `1e-8` |
| Convexity | `1e-6` |
| Yield from clean price | `1e-10` |
| Yield to call (QuantLib bond that matures on the call date and redeems at the call price) | price `1e-8`, yield `1e-10` |

This cross-check caught a real bug: under `30/360` with settlement on the 31st, the fractional period was off by one day. See [ai-audit-log.md](ai-audit-log.md).

## Edge cases and adversarial inputs

| Area | What's tested |
|---|---|
| Day counts (`test_daycount.py`, 31 tests) | 30/360 Bond vs 30E/360 on the 31st and at the end of February; ISDA across 2 and 3 years and in year 9999; SEBI with 29 February on the period start, on the period end, and in century years; zero-length periods; reversed dates |
| Calendars (`test_calendar.py`, 33 tests) | Each rolling convention; modified following at month end; holiday after a weekend; endless holidays raise instead of hanging; `date.max` overflow is an engine error; BOM and comments in calendar files |
| Schedules (`test_schedule.py`, 21 tests) | No end-of-month drift after February; 29 February maturity; short first stubs; single-period stubs; amortization on and off the grid; coupon paid on a holiday |
| Projection (`test_projection.py`, 22 tests) | T+0 and T+1 over weekends and holidays; settlement on the issue date and on a coupon date; record-date boundaries; ex-coupon in the final period; amortizing ex-coupon; one-day 30/360 stub |
| Pricing (`test_reference.py`) | Closed forms for zero-coupon and par bonds; unreachable prices; the exact domain edges `−10%` and `500%`; derivative vs central difference; yield-insensitive bonds |
| Batch (`test_batch.py`) | 100-year monthly bonds (relative tolerance); unreachable and non-finite prices are flagged, not raised; empty batch; wrong-length inputs |
| Validation (`test_validation.py`, 65 tests) | Every field: wrong type, out of range, `NaN`, `datetime` instead of `date`, tenor over 100 years, unsorted or duplicate schedules |
| Input files (`test_io.py`) | Exact `Decimal` parsing of JSON floats; `NaN` literals; unknown and missing fields; duplicate ids; bad headers; bad dates; non-numeric values |
| CLI (`test_cli.py`) | Missing inputs and missing calendar folder (exit 2); a trade date of 9999-12-31 becomes a rejection; a `YIELD` quote on a yield-insensitive bond; `bench --n 0` rejected |
| Callable bonds (`test_workout.py`) | Calls off the coupon grid; calls already passed; calls inside their ex-coupon window; call yields below −10% and above 500% |
| Docs (`test_docs.py`) | SUBMISSION is at most 800 words, header filled, 8 sections in order; no placeholders; all relative links resolve |

## Test inventory

| File | Tests | What it covers |
|---|---|---|
| `test_validation.py` | 65 | Term-sheet field rules |
| `test_daycount.py` | 37 | Day-count conventions |
| `test_calendar.py` | 36 | Calendars and business-day rolling |
| `test_reference.py` | 29 | `Decimal` pricer, yield solver, risk |
| `test_schedule.py` | 27 | Coupon schedule generation |
| `test_curve.py` | 26 | Zero curve and z-spread |
| `test_projection.py` | 24 | Settlement, accrued, ex-coupon, exponents |
| `test_io.py` | 17 | Loaders and writers |
| `test_workout.py` | 15 | Yield to call and yield to worst |
| `test_batch.py` | 13 | NumPy batch engine and parity |
| `test_cli.py` | 11 | End-to-end CLI runs and exit codes |
| `test_invariants.py` | 8 | Cross-module properties |
| `test_docs.py` | 8 | README and SUBMISSION checks |
| `test_synth.py` | 4 | Synthetic portfolio generator |
| `test_quantlib_parity.py` | 3 | QuantLib cross-checks |
| `test_bench.py` | 1 | Benchmark harness |
| `test_smoke.py` | 1 | Package imports |
| **Total** | **325** | |

Counts are per collected test, so each parametrized case counts once. The edge-case table above counts test functions, which is why some numbers differ.

## Shared test helpers

- `tests/conftest.py`: the Hypothesis profiles, an autouse fixture that runs every test inside `engine_context()`, the `gs2033` fixture (a 7.18% semiannual 30/360 bond) and `make(...)` for building term sheets.
- `tests/strategies.py`: Hypothesis strategies for term sheets across every convention, legal settlement dates, yields, and QuantLib-compatible regular bonds.
- `tests/helpers.py`: `sensitive` (does the price depend on yield?) and exact-comparison helpers.
