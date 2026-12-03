# AI Assistance Audit Log

Tools used: Claude / Gemini coding assistants

| Date | What the AI produced | How it was caught | Fix |
|---|---|---|---|
| 2026-12-03 | `projection.py` computed the `STREET` fractional exponent `w` directly as `yf(settle, end_c) / yf(ref_start_c, end_c)`. Under `30/360-BOND`, this is not additive and is off by 1 day when `settle` is the 31st (e.g. 45/180 instead of 44/180). | QuantLib cross-check on 30/360 settlement on the 31st of a month. | Changed `w` to the SIA `E - A` formula `(yf(start_c, end_c) - yf(start_c, settle)) / yf(ref_start_c, end_c)` with reference `(ref_start_c, end_c)` and added `test_30_360_settle_on_31st_uses_e_minus_a`. |
| 2026-12-03 | QuantLib `ActualActual(ActualActual.Bond, schedule)` diverges on single-period `ACT/ACT-ICMA` short stubs (uses a 270/135-day heuristic instead of the backward quasi-coupon period `[2023-12-15, 2024-06-15]` = 183 days). | Cross-check of single-period ICMA short stub against QuantLib `FixedRateBond`. | Kept and pinned our backward quasi-period ICMA convention (`ref_start = quasi_start`) in `tests/test_schedule.py` (`test_icma_stub_convention_pinned_to_quasi_period`). |
