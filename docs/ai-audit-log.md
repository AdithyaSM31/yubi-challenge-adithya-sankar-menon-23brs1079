# AI Assistance Audit Log

Tools used: Claude / Gemini coding assistants

| Date | What the AI produced | How it was caught | Fix |
|---|---|---|---|
| 2026-12-03 | `projection.py` computed the `STREET` fractional exponent `w` directly as `yf(settle, end_c) / yf(ref_start_c, end_c)`. Under `30/360-BOND`, this is not additive and is off by 1 day when `settle` is the 31st (e.g. 45/180 instead of 44/180). | QuantLib cross-check on 30/360 settlement on the 31st of a month. | Changed `w` to the SIA `E - A` formula `(yf(start_c, end_c) - yf(start_c, settle)) / yf(ref_start_c, end_c)` with reference `(ref_start_c, end_c)` and added `test_30_360_settle_on_31st_uses_e_minus_a`. |
| 2026-12-03 | QuantLib `ActualActual(ActualActual.Bond, schedule)` diverges on single-period `ACT/ACT-ICMA` short stubs (uses a 270/135-day heuristic instead of the backward quasi-coupon period `[2023-12-15, 2024-06-15]` = 183 days). | Cross-check of single-period ICMA short stub against QuantLib `FixedRateBond`. | Kept and pinned our backward quasi-period ICMA convention (`ref_start = quasi_start`) in `tests/test_schedule.py` (`test_icma_stub_convention_pinned_to_quasi_period`). |
| 2026-12-03 | Treated a price of `1e6` as "unreachable" in the Task 9 spec. | A probe showed a 100-year monthly bond at 15% prices at `9.2e6` at `Y_MIN`. | Build unreachable prices from each row's own `P(Y_MIN)` and `P(Y_MAX)`. |
| 2026-12-03 | Specified an absolute `1e-9` parity tolerance for every price. | `float64` cannot meet it at `9e6` (one rounding step is already about `2e-9`). | Relative tolerance of `1e-12` for very large prices. |
| 2026-12-04 | Wrote a test that solved a mid-period bond priced at `Z_MAX`. | Clean price came out negative and was correctly rejected. | Settle on the issue date, where accrued is 0. |
| 2026-12-04 | Quoted the amortizing sample bond at `99.50` after 30 of its face had been repaid. | The sample run rejected it as out of reach. | Prices are per 100 of original face, so `69.80`. |
| 2026-12-04 | The 83x discounting speed-up only handled unit-spaced exponents. | Benchmark reference p99 was 622 ms; XIRR solves took 381 ms. | Use `q ** days` when exponents are exactly `days / 365`, giving ~26 ms. |
| 2026-12-04 | The YTW spec failed the whole row when any call yield was out of reach. | In a sweep of 1,500 callable bonds, 31 failed on calls whose yield was above 500%, which can never be the worst. | Skip calls above `Y_MAX`, but still fail below `Y_MIN`. |
