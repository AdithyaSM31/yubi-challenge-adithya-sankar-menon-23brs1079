# Bond Pricing Engine Implementation Plan (Yubi Problem 1)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A deterministic, high-throughput fixed-income pricing engine that turns term sheets + market quotes into clean/dirty price, accrued interest, yield, and price sensitivity (duration, convexity, DV01, price–yield elasticity), with Indian-market conventions and machine-checked invariants.

**Architecture:** Two engines share one schedule/projection layer. A *reference engine* in `decimal.Decimal` (34 significant digits, ROUND_HALF_EVEN) is the source of truth; a *batch engine* in NumPy float64 prices whole portfolios as padded matrices with a vectorised safeguarded-Newton yield solver. Correctness is proven three ways: hand-computed textbook values, QuantLib cross-checks, and batch-vs-reference parity under Hypothesis-generated out-of-sample bonds.

**Tech Stack:** Python 3.12, NumPy (only runtime dependency), uv + `uv.lock` for pinning, pytest + Hypothesis + QuantLib (test-only), Docker + Docker Compose.

**Spec:** `C:\Users\adith\Downloads\VIT X Yubi Assignment  (1).pdf` (Problem 1). The "Design decisions" section below is the spec this plan argues from; where the PDF is vague, the decision is recorded there and must be defended in SUBMISSION.md.

## Timeline (deadline: Sunday 2026-12-06, 17:00 IST — confirm with coordinator)

| When | Tasks | Exit criterion |
|---|---|---|
| Thu 3 Dec evening | 1 | `docker compose up --build` runs an empty test suite green |
| Fri 4 Dec | 2, 3, 4, 5 | Day counts, calendars, schedules fully tested |
| Sat 5 Dec morning | 6, 7, 8 | Reference engine + invariants + QuantLib parity green |
| Sat 5 Dec afternoon/night | 9, 10, 11 | Batch engine, curve, CLI, benchmark working end to end |
| Sun 6 Dec until 14:00 | 12 (+13/14 only if ahead) | README, SUBMISSION.md, clean Docker run timed |
| **Sun 6 Dec 15:00** | **Freeze** | Push, record SHA, submit. Nothing after 15:00 except the submission email |

If behind schedule, cut in this order: Task 14 → Task 13 → Task 10. Never cut Tasks 8, 9, 12.

## Design decisions (the spec gaps, resolved)

1. **Units.** All prices and amounts are per 100 of *original* face. No `face_value` field.
2. **Rates** are decimals (`0.0718` = 7.18%). JSON is parsed with `parse_float=Decimal` so `7.18` never passes through binary float.
3. **Day counts supported** (`DayCount` values):
   - `ACT/ACT-ICMA` — `days(start,end) / (f × days(period_start, period_end))`. Short first stub: use the quasi-period `[period_end − 12/f months, period_end]` as the denominator.
   - `ACT/ACT-ISDA` — split by calendar year: `days_in_365_year/365 + days_in_366_year/366`.
   - `ACT/ACT-SEBI` — `days(start,end) / B`, where `B = 366` if the *coupon period* `[period_start, period_end)` contains a 29 February, else `365`. Half-open to match which days earn interest: `end − start` counts `start … end−1`, so a 29 Feb on the period start is an accrual day and one on the period end is not (SEBI circular of Nov 2016 on interest computation for listed debt — **verify wording before the defense**).
   - `ACT/365F`, `ACT/360`.
   - `30/360-BOND` (ISDA Bond Basis): `D1=31→30`; `D2=31→30` only if `D1≥30`.
   - `30E/360` (Eurobond): `D1=31→30`, `D2=31→30`.
4. **Coupon amount** for a period = `notional_outstanding × coupon_rate × year_fraction(dc, accrual_start, accrual_end, period refs)`. ICMA and 30/360 therefore pay exactly `c/f` on regular periods; SEBI/ACT-365F pay by actual days.
5. **Schedule generation:** backward from maturity in steps of `12/f` months, each date computed from the *maturity anchor* (`maturity − k·12/f months`), never chained from the previous date (chaining drifts: 31 Aug → 28 Feb → 28 Aug). Day clipped to month length. If `end_of_month` and maturity is a month end, every date is a month end. Generation stops at the first date ≤ issue; the issue→first-date period is a short stub. Long stubs are not supported (rejected, documented as a limit). Frequencies: 1, 2, 4, 12.
6. **Business days:** accrual dates are unadjusted. Coupon payment dates use `payment_convention` (default `FOLLOWING`); the final redemption uses `maturity_convention` (default `PRECEDING`) — this mirrors the SEBI rule (coupon on holiday → next working day, interest not recomputed; redemption on holiday → previous working day). Weekend = Saturday, Sunday plus a holiday CSV per calendar.
7. **Settlement:** `settlement = add_business_days(adjust(trade_date, FOLLOWING), settlement_lag)` (default T+1; a weekend/holiday trade is treated as booked on the next business day). Valid iff `issue_date ≤ settlement < final payment_date` (the final payment date is ≤ maturity when maturity rolls PRECEDING).
8. **Current period** is the one with `accrual_start ≤ settle < accrual_end`. On a coupon date, accrued = 0 and that coupon is already paid (excluded).
9. **Ex-coupon:** `record_date = payment_date − ex_coupon_days` calendar days. If `settle ≥ record_date`, the buyer does not receive the current period's coupon *or* principal: those flows are dropped and accrued becomes `accrued − coupon` (negative). The record-date holder receives everything paid on that date (coupon and redemption are never split between holders), so settling in the **final** period's ex-coupon window raises `SettlementOutOfRange` — nothing is left to deliver. With `ex_coupon_days = 0` this still fires when the payment was rolled PRECEDING to before settlement (already paid). Accrued (cum) `= coupon × yf(start, settle)/yf(start, end)` with the period's own dates as reference (0 if the denominator is 0, e.g. a one-day 30/360 stub); this equals `notional × c × yf(start, settle)` for every day count, including ICMA stubs.
10. **Yield conventions** (`YieldConvention`), unified as `dirty = Σ CFᵢ × (1 + y/g)^(−eᵢ)`:
    - `STREET` (G-sec style): `g = f`, `eᵢ = (k−1) + w` where `k` is the period index counted from the current period (k=1) and `w = (yf(current_start, current_end) − yf(current_start, settle)) / yf(ref_start, current_end)`, all three with reference `(ref_start, current_end)`, where `ref_start` is the quasi-coupon date for a short first stub and `accrual_start` otherwise. This is the SIA convention DSC = E − A (QuantLib does the same). Do **not** use `yf(settle, current_end)`: 30/360 is not additive, so for a settlement on the 31st it is one day off (caught by the Task 6 QuantLib cross-check; logged in the AI audit log). Exponents are assigned *before* ex-coupon flows are dropped.
    - `XIRR` (SEBI corporate-bond style): `g = 1`, `eᵢ = days(settle, payment_dateᵢ)/365`.
11. **Risk measures** with `tᵢ = eᵢ/g` in years and `PVᵢ = CFᵢ (1+y/g)^(−eᵢ)`, `P = Σ PVᵢ` (dirty):
    - Macaulay `D = Σ tᵢ PVᵢ / P`; Modified `D* = D / (1 + y/g)`
    - Convexity `C = Σ PVᵢ tᵢ (tᵢ + 1/g) / (P (1 + y/g)²)`
    - `DV01 = D* × P / 10000`
    - **"Price elasticity of demand" interpretation:** the PDF's phrase is read as the elasticity of price with respect to yield, `ε = (dP/P)/(dy/y) = −D* × y`. State this interpretation explicitly in SUBMISSION.md §1.
12. **Yield solver:** safeguarded Newton (Newton step; bisect whenever the step leaves the bracket or fails to halve the bracket). Domain `Y_MIN = −0.10`, `Y_MAX = 5.0` (a wider negative bound such as −50% makes absurd prices "reachable": a 30-year monthly bond prices in the millions at −50%). If the target dirty price is not inside `[P(Y_MAX), P(Y_MIN)]` raise `YieldNotFound`. Reference: stop when `|Δy| < 1e-28` or 200 iterations; batch: `|Δy| < 1e-13` or 100 iterations.
13. **Precision policy:** reference engine runs every computation inside `decimal.localcontext()` with `prec=34, rounding=ROUND_HALF_EVEN`. No rounding inside the engine; rounding (price 4 dp, yield 4 dp of percent) happens only when writing output files.
14. **Determinism:** no threads, no wall-clock, no randomness in the engine. Hypothesis runs with `derandomize=True`. Batch results for an identical input are bit-identical.
15. **Curve pricing:** zero curve of `(t_years, continuously-compounded zero rate)` pillars, interpolation linear in `r·t` (log-linear discount factors), flat extrapolation of `r`. Time from settlement to payment date by ACT/365F. Z-spread is a parallel add-on to `r`.

## Global Constraints

- Hard cutoff: **Sunday, 5:00 PM IST**; commits after it disqualify. Self-imposed freeze 15:00.
- Repo layout exactly: `README.md`, `SUBMISSION.md`, `Dockerfile`, `src/`, `tests/` at the root (extra files such as `compose.yaml`, `Makefile`, `data/`, `scripts/`, `docs/` are allowed).
- One command in README builds and runs end to end on sample data **within 3 minutes**: `docker compose up --build`.
- **Strict dependency pinning:** `uv.lock` committed; Dockerfile uses `uv sync --frozen`; base image pinned by digest; uv image pinned by exact version.
- Automated tests must demonstrate core invariants (Task 8 and Task 9 are the evidence).
- No hardcoded answers, lookup tables of prices, or over-fitting: everything must work on Hypothesis-generated out-of-sample bonds.
- SUBMISSION.md ≤ **800 words**, header + 8 sections exactly as the PDF template, including a mandatory **AI Assistance Audit Log** with at least one real AI-generated bug, its diagnosis and fix.
- Windows host: add `.gitattributes` with `* text=auto eol=lf` so shell scripts are not CRLF inside the Linux container.
- From Task 1 onward keep `docs/ai-audit-log.md`: every time an AI tool produces wrong logic, write date, what it generated, how a test caught it, the fix. SUBMISSION.md §8 is written from this file.

## Review Focus

1. **Settlement outside `[issue, maturity)`** (trade on maturity day, or before issue) → `SettlementOutOfRange` with the dates in the message; the CLI records a rejection and keeps going. Test: Task 6.
2. **Unreachable price** (clean ≤ 0, or above the sum of undiscounted flows at Y_MIN, e.g. 10 000) → `YieldNotFound` in the reference engine; `NaN` + `converged=False` in the batch engine; CLI rejection row. Tests: Tasks 7, 9, 11.
3. **Settlement inside the ex-coupon window, or exactly on a coupon date whose payment is holiday-shifted** → negative accrued / zero accrued, correct flows dropped. Test: Task 6.
4. **Month-end and 29-February maturities** with and without `end_of_month` → no date drift. Test: Task 5.
5. **Malformed input rows** (unknown day count, non-numeric price, missing field, duplicate `bond_id`, quote for an unknown bond, coupon given as a JSON float) → per-row rejection with reason, the rest still priced, coupon exactly `Decimal("0.0718")`. Test: Task 11.

---

## File Structure

```
.gitattributes, .dockerignore, Dockerfile, compose.yaml, Makefile, pyproject.toml, uv.lock
README.md, SUBMISSION.md
scripts/run_all.sh                 # tests → sample run → benchmark (container CMD)
data/sample/termsheets.json        # ~8 bonds covering every convention
data/sample/quotes.csv             # ~30 quotes incl. 3 deliberately bad rows
data/sample/curve.csv              # zero-curve pillars
data/calendars/IN_SAMPLE.csv       # illustrative holidays, not authoritative
docs/ai-audit-log.md
src/bondengine/
  __init__.py, __main__.py
  errors.py        # exception hierarchy
  domain.py        # enums + frozen dataclasses (no logic)
  validation.py    # term-sheet validation rules
  daycount.py      # year fractions
  calendar.py      # business-day calendars
  schedule.py      # coupon schedule generation
  projection.py    # settlement, accrued, ex-coupon, cash-flow projection
  pricing/__init__.py
  pricing/reference.py  # Decimal pricer, yield solver, risk
  pricing/batch.py      # NumPy matrix pricer, vectorised solver
  pricing/curve.py      # zero curve, curve price, z-spread
  io.py            # JSON/CSV loading with rejections, result writing
  synth.py         # seeded synthetic portfolio generator
  bench.py         # benchmark harness
  cli.py           # `run` and `bench` commands
tests/
  conftest.py, strategies.py
  test_daycount.py, test_calendar.py, test_schedule.py, test_projection.py
  test_reference.py, test_invariants.py, test_quantlib_parity.py
  test_batch.py, test_curve.py, test_io.py, test_cli.py, test_docs.py
```

---

### Task 1: Repository, tooling and container skeleton

**Files:**
- Create: `pyproject.toml`, `uv.lock`, `.gitattributes`, `.dockerignore`, `.gitignore`, `Dockerfile`, `compose.yaml`, `Makefile`, `scripts/run_all.sh`, `src/bondengine/__init__.py`, `src/bondengine/__main__.py`, `tests/conftest.py`, `tests/test_smoke.py`, `docs/ai-audit-log.md`

**Interfaces:**
- Produces: importable package `bondengine`; Hypothesis profiles `dev` and `ci`; container whose CMD is `sh scripts/run_all.sh`.

- [ ] **Step 1: Check prerequisites** — run `git --version`, `uv --version`, `docker --version`, `docker compose version`. Install whichever is missing (Docker Desktop, uv) before continuing.
- [ ] **Step 2: Initialise** — in `C:\Users\adith\Downloads\Yubi`: `git init`, `uv init --package --name bondengine --python 3.12` (src layout), `uv add numpy`, `uv add --dev pytest hypothesis QuantLib pytest-cov`. Confirm `uv.lock` exists. Remote: `https://github.com/AdithyaSM31/yubi-challenge-adithya-sankar-menon-23brs1079.git` (private for now; make it public or add reviewer handles before submitting).
- [ ] **Step 3: Write `tests/conftest.py`** — register Hypothesis profiles `dev` (`max_examples=100`) and `ci` (`max_examples=300`), both with `deadline=None, derandomize=True`; load the profile named by env var `HYPOTHESIS_PROFILE` (default `dev`). Write `tests/test_smoke.py`:

```python
def test_package_imports():
    import bondengine
    assert bondengine.__name__ == "bondengine"
```

- [ ] **Step 4: Run** `uv run pytest -q` → Expected: `1 passed`.
- [ ] **Step 5: Container** — `Dockerfile`: `FROM python:3.12-slim@sha256:<digest>` (get the digest with `docker pull python:3.12-slim` then `docker inspect --format "{{index .RepoDigests 0}}" python:3.12-slim`); `COPY --from=ghcr.io/astral-sh/uv:<exact version> /uv /uvx /bin/`; copy `pyproject.toml uv.lock`, `uv sync --frozen --no-install-project`, copy the rest, `uv sync --frozen`; `ENV HYPOTHESIS_PROFILE=ci PYTHONHASHSEED=0`; `CMD ["sh","scripts/run_all.sh"]`. `compose.yaml`: one service `engine`, `build: .`, volume `./out:/app/out`. `.dockerignore`: `.git`, `.venv`, `out`, `__pycache__`, `.pytest_cache`, `.hypothesis`. `scripts/run_all.sh` (`set -e`): `uv run --frozen pytest -q`; later tasks append the run and bench commands (always `uv run --frozen`). `Makefile` target `run: docker compose up --build`. `.gitattributes`: `* text=auto eol=lf`.
- [ ] **Step 6: Verify** `docker compose up --build` → Expected: build succeeds, `1 passed`, container exits 0.
- [ ] **Step 7: Commit** — `git add -A` then `git commit -m "chore: scaffold package, pinned deps, container"`; push to GitHub.

---

### Task 2: Domain model, errors, validation

**Files:**
- Create: `src/bondengine/errors.py`, `src/bondengine/domain.py`, `src/bondengine/validation.py`
- Test: `tests/test_validation.py`

**Interfaces:**
- Produces (`errors.py`): `BondEngineError(Exception)`; subclasses `InvalidTermSheet`, `SettlementOutOfRange`, `YieldNotFound`, `UnsupportedConvention`.
- Produces (`domain.py`, all `@dataclass(frozen=True, slots=True)`, all money/rate fields `Decimal`):
  - `class DayCount(StrEnum)`: `ACT_ACT_ICMA="ACT/ACT-ICMA"`, `ACT_ACT_ISDA="ACT/ACT-ISDA"`, `ACT_ACT_SEBI="ACT/ACT-SEBI"`, `ACT_365F="ACT/365F"`, `ACT_360="ACT/360"`, `THIRTY_360_BOND="30/360-BOND"`, `THIRTY_E_360="30E/360"`
  - `class BusinessDayConvention(StrEnum)`: `UNADJUSTED`, `FOLLOWING`, `MODIFIED_FOLLOWING`, `PRECEDING`
  - `class YieldConvention(StrEnum)`: `STREET`, `XIRR`
  - `TermSheet(bond_id: str, issue_date: date, maturity_date: date, coupon_rate: Decimal, frequency: int, day_count: DayCount, yield_convention: YieldConvention = STREET, payment_convention = FOLLOWING, maturity_convention = PRECEDING, calendar: str = "WEEKEND", end_of_month: bool = True, settlement_lag: int = 1, ex_coupon_days: int = 0, amortization: tuple[tuple[date, Decimal], ...] = (), call_schedule: tuple[tuple[date, Decimal], ...] = ())`
  - `CouponPeriod(accrual_start: date, accrual_end: date, payment_date: date, notional: Decimal, coupon: Decimal, principal: Decimal, ref_start: date)` (`ref_start` added in Task 6: quasi-coupon date for a short first stub, else `accrual_start`)
  - `Projection(bond_id: str, settlement_date: date, amounts: tuple[Decimal, ...], exponents: tuple[Decimal, ...], payment_dates: tuple[date, ...], base: int, accrued: Decimal)`
  - `RiskMeasures(macaulay_duration, modified_duration, convexity, dv01, price_yield_elasticity)` — all `Decimal`
  - `PricingResult(bond_id: str, settlement_date: date, yield_: Decimal, clean_price: Decimal, dirty_price: Decimal, accrued: Decimal, risk: RiskMeasures)`
  - `Quote(row_id: str, bond_id: str, trade_date: date, quote_type: Literal["PRICE","YIELD"], value: Decimal)`
  - `Rejection(record_id: str, reason: str)`
- Produces (`validation.py`): `validate_term_sheet(term: TermSheet) -> None`, raises `InvalidTermSheet(reason)`.

- [ ] **Step 1: Write failing tests** in `tests/test_validation.py` — one valid baseline `TermSheet` fixture (`bond_id="GS2033"`, issue 2023-07-24, maturity 2033-07-24, coupon `Decimal("0.0718")`, f=2, `30/360-BOND`), and parametrised cases that must raise `InvalidTermSheet`:

```python
@pytest.mark.parametrize("change", [
    {"coupon_rate": Decimal("-0.01")}, {"coupon_rate": Decimal("1")},
    {"frequency": 3}, {"maturity_date": date(2023, 7, 24)},
    {"maturity_date": date(2124, 7, 25)},              # > 100 years
    {"settlement_lag": 6}, {"ex_coupon_days": 31},
    {"amortization": ((date(2028, 7, 24), Decimal("60")), (date(2030, 7, 24), Decimal("50")))},  # > 100
    {"call_schedule": ((date(2028, 7, 24), Decimal("0")),)},
])
def test_invalid_term_sheets_rejected(base, change):
    with pytest.raises(InvalidTermSheet):
        validate_term_sheet(dataclasses.replace(base, **change))
```

- [ ] **Step 2: Run** `uv run pytest tests/test_validation.py -v` → Expected: FAIL (ImportError).
- [ ] **Step 3: Implement** the three modules. Rules: `0 ≤ coupon_rate < 1`; `frequency ∈ {1,2,4,12}`; `issue < maturity ≤ issue + 100 years`; `0 ≤ settlement_lag ≤ 5`; `0 ≤ ex_coupon_days ≤ 30`; amortization amounts `> 0` summing to `≤ 100`, dates strictly increasing and `< maturity`; call prices `> 0`, call dates within `(issue, maturity)`. Schedule-dependent checks (amortization date must be a coupon date) belong to Task 5. Every error message names the offending field and value.
- [ ] **Step 4: Run** the tests → Expected: PASS.
- [ ] **Step 5: Commit** `feat: domain model, errors, term-sheet validation`.

---

### Task 3: Day-count conventions

**Files:**
- Create: `src/bondengine/precision.py` (`PREC = 34`, `engine_context()` → `decimal.localcontext(prec=PREC, rounding=ROUND_HALF_EVEN)`; every Decimal computation in the engine runs inside it)
- Create: `src/bondengine/daycount.py`
- Create: `tests/helpers.py` (`D(n, d)` = `n/d` inside `engine_context()`; `close(a, b, tol=Decimal("1e-30"))`)
- Test: `tests/test_daycount.py`

**Interfaces:**
- Consumes: `DayCount`, `UnsupportedConvention`.
- Produces: `day_count_days(dc: DayCount, start: date, end: date) -> int` (actual days, or 30/360 days for the 30/360 family); `year_fraction(dc: DayCount, start: date, end: date, period_start: date | None = None, period_end: date | None = None, frequency: int | None = None) -> Decimal`. ICMA needs all three optional args; SEBI needs `period_start/period_end`; missing → `ValueError`.

- [ ] **Step 1: Write failing tests** (exact `Decimal` equality, computed inside a 34-digit context):

```python
def D(n, d): return Decimal(n) / Decimal(d)

def test_act_365f():  assert year_fraction(DayCount.ACT_365F, date(2024,1,1), date(2024,7,1)) == D(182, 365)
def test_act_360():   assert year_fraction(DayCount.ACT_360,  date(2024,1,1), date(2024,7,1)) == D(182, 360)
def test_act_act_isda_spans_years():
    assert year_fraction(DayCount.ACT_ACT_ISDA, date(2023,11,1), date(2024,3,1)) == D(61,365) + D(60,366)
def test_30_360_bond_feb_end():
    assert year_fraction(DayCount.THIRTY_360_BOND, date(2024,1,31), date(2024,2,29)) == D(29, 360)
def test_30_360_bond_vs_30e_d2_31():
    assert year_fraction(DayCount.THIRTY_360_BOND, date(2024,2,29), date(2024,8,31)) == D(182, 360)
    assert year_fraction(DayCount.THIRTY_E_360,    date(2024,2,29), date(2024,8,31)) == D(181, 360)
def test_icma_quarter_of_semiannual_period():
    yf = year_fraction(DayCount.ACT_ACT_ICMA, date(2024,1,24), date(2024,4,24),
                       date(2024,1,24), date(2024,7,24), 2)
    assert yf == D(91, 364)
def test_sebi_leap_period_uses_366():
    assert year_fraction(DayCount.ACT_ACT_SEBI, date(2023,6,1), date(2023,12,1),
                         date(2023,6,1), date(2024,6,1)) == D(183, 366)
def test_sebi_leap_year_but_no_feb29_in_period_uses_365():
    assert year_fraction(DayCount.ACT_ACT_SEBI, date(2024,3,1), date(2024,9,1),
                         date(2024,3,1), date(2024,9,1)) == D(184, 365)
def test_zero_length_is_zero():
    for dc in DayCount:
        assert year_fraction(dc, date(2024,5,5), date(2024,5,5), date(2024,1,1), date(2024,7,1), 2) == 0
```

- [ ] **Step 2: Run** → FAIL. **Step 3: Implement** per Design decision 3 (`end < start` → `ValueError`). **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `feat: day-count conventions incl. SEBI actual/actual`.

---

### Task 4: Business-day calendars

**Files:**
- Create: `src/bondengine/calendar.py`, `data/calendars/IN_SAMPLE.csv` (columns `date,description`; ~15 illustrative dates for 2024–2027, header comment that it is not an authoritative exchange calendar)
- Test: `tests/test_calendar.py`

**Interfaces:**
- Produces: `class HolidayCalendar(name: str, holidays: frozenset[date], weekend: frozenset[int] = frozenset({5, 6}))` with `is_business_day(d: date) -> bool`, `adjust(d: date, conv: BusinessDayConvention) -> date`, `add_business_days(d: date, n: int) -> date`; `WEEKEND_ONLY: HolidayCalendar` (name `"WEEKEND"`); `load_calendar(path: Path, name: str) -> HolidayCalendar`; `load_calendars(directory: Path) -> dict[str, HolidayCalendar]` (one per `*.csv`, keyed by file stem, plus `"WEEKEND"`; used by the CLI in Task 11). `HolidayCalendar` is a frozen dataclass whose `__post_init__` rejects non-`date` holidays (including `datetime`) and weekend sets that are not a proper subset of 0–6. `add_business_days(d, 0)` returns `d` unchanged; negative `n` steps backwards.

- [ ] **Step 1: Write failing tests:**

```python
def test_following_saturday_to_monday():
    assert WEEKEND_ONLY.adjust(date(2025,3,15), BDC.FOLLOWING) == date(2025,3,17)
def test_preceding_sunday_to_friday():
    assert WEEKEND_ONLY.adjust(date(2025,3,16), BDC.PRECEDING) == date(2025,3,14)
def test_modified_following_does_not_cross_month():
    assert WEEKEND_ONLY.adjust(date(2025,5,31), BDC.FOLLOWING) == date(2025,6,2)
    assert WEEKEND_ONLY.adjust(date(2025,5,31), BDC.MODIFIED_FOLLOWING) == date(2025,5,30)
def test_holiday_is_skipped():
    cal = HolidayCalendar("T", frozenset({date(2024,9,16)}))
    assert cal.adjust(date(2024,9,16), BDC.FOLLOWING) == date(2024,9,17)
def test_add_business_days_over_weekend():
    assert WEEKEND_ONLY.add_business_days(date(2025,3,14), 1) == date(2025,3,17)
def test_unadjusted_is_identity():
    assert WEEKEND_ONLY.adjust(date(2025,3,15), BDC.UNADJUSTED) == date(2025,3,15)
```

- [ ] **Step 2–4:** Run → FAIL; implement; run → PASS. `adjust` must terminate even for a calendar with a run of holidays (loop bound 366 iterations, then `ValueError`).
- [ ] **Step 5: Commit** `feat: holiday calendars and business-day conventions`.

---

### Task 5: Coupon schedule generation

**Files:**
- Create: `src/bondengine/schedule.py`
- Test: `tests/test_schedule.py`

**Interfaces:**
- Consumes: `TermSheet`, `CouponPeriod`, `year_fraction`, `HolidayCalendar`, `InvalidTermSheet`.
- Produces: `add_months(anchor: date, months: int, end_of_month: bool) -> date` (negative `months` allowed); `generate_schedule(term: TermSheet, cal: HolidayCalendar) -> tuple[CouponPeriod, ...]`.

- [ ] **Step 1: Write failing tests** (use `WEEKEND_ONLY` unless stated):

```python
def test_regular_semiannual_count_and_bounds(gs2033):
    s = generate_schedule(gs2033, WEEKEND_ONLY)
    assert len(s) == 20
    assert (s[0].accrual_start, s[0].accrual_end) == (date(2023,7,24), date(2024,1,24))
    assert s[-1].accrual_end == date(2033,7,24) and s[-1].principal == 100

def test_eom_feb29_maturity_no_drift():           # Review Focus 4
    t = make(issue=date(2025,8,31), maturity=date(2028,2,29), f=2, eom=True)
    ends = [p.accrual_end for p in generate_schedule(t, WEEKEND_ONLY)]
    assert ends == [date(2026,2,28), date(2026,8,31), date(2027,2,28), date(2027,8,31), date(2028,2,29)]

def test_no_eom_anchor_day_29_gives_short_stub():  # Review Focus 4
    t = make(issue=date(2025,8,31), maturity=date(2028,2,29), f=2, eom=False)
    s = generate_schedule(t, WEEKEND_ONLY)
    assert [p.accrual_end for p in s][:2] == [date(2026,2,28), date(2026,8,29)]
    assert len(s) == 5 and s[0].accrual_start == date(2025,8,31)

def test_short_first_stub_icma_coupon():
    t = make(issue=date(2024,3,10), maturity=date(2027,6,15), f=2, c="0.08", dc=DayCount.ACT_ACT_ICMA)
    s = generate_schedule(t, WEEKEND_ONLY)
    assert len(s) == 7 and s[0].accrual_end == date(2024,6,15)
    assert close(s[0].coupon, Decimal(100) * Decimal("0.08") * Decimal(97) / (2 * Decimal(183)))

def test_payment_dates_adjusted_accrual_dates_not():
    t = make(issue=date(2024,3,16), maturity=date(2025,3,16), f=2)
    s = generate_schedule(t, WEEKEND_ONLY)
    assert s[0].payment_date == date(2024,9,16)
    assert s[1].accrual_end == date(2025,3,16) and s[1].payment_date == date(2025,3,14)  # PRECEDING at maturity

def test_amortization_reduces_notional():
    t = make(issue=date(2024,1,1), maturity=date(2027,1,1), f=1, c="0.10",
             dc=DayCount.ACT_ACT_ICMA, amortization=((date(2026,1,1), Decimal("40")),))
    s = generate_schedule(t, WEEKEND_ONLY)
    assert [p.principal for p in s] == [0, 40, 60]
    assert [p.coupon for p in s] == [10, 10, 6]

def test_amortization_date_not_on_schedule_rejected():
    t = make(issue=date(2024,1,1), maturity=date(2027,1,1), f=1,
             amortization=((date(2025,6,1), Decimal("40")),))
    with pytest.raises(InvalidTermSheet):
        generate_schedule(t, WEEKEND_ONLY)
```

Add to `tests/conftest.py` in this task: `make(issue, maturity, f, c="0.07", dc=DayCount.THIRTY_360_BOND, eom=True, yc=YieldConvention.STREET, ex_coupon_days=0, amortization=())` returning a valid `TermSheet` (`bond_id="T"`); fixture `gs2033` already exists from Task 2, and `close`/`D` come from `tests/helpers.py` (Task 3) for Decimal comparisons where operation order can change the 34th digit.

- [ ] **Step 2: Run** → FAIL. **Step 3: Implement** per Design decisions 4–6. `generate_schedule` first calls `validate_term_sheet(term)` and raises `ValueError` if `cal.name != term.calendar`. Year-fraction reference period: ICMA short stub → `(quasi_start, accrual_end)` where `quasi_start` is the first generated date ≤ issue; every other case → `(accrual_start, accrual_end)`. Principal at final period = 100 − sum(amortization). Notional of a period = 100 − principal paid at earlier `accrual_end`s. **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `feat: anchor-based schedule generation with stubs, EOM, amortization`. Log any AI drift bug (chained month adds) in `docs/ai-audit-log.md`.

---

### Task 6: Settlement, accrued interest, ex-coupon, cash-flow projection

**Files:**
- Create: `src/bondengine/projection.py`
- Test: `tests/test_projection.py`

**Interfaces:**
- Consumes: `generate_schedule`, `year_fraction`, `HolidayCalendar`, `SettlementOutOfRange`.
- Produces: `settlement_date(term: TermSheet, trade_date: date, cal: HolidayCalendar) -> date`; `project(term: TermSheet, settle: date, cal: HolidayCalendar) -> Projection` (flows with `amount = coupon + principal`, `base`/`exponents` per Design decision 10).

- [ ] **Step 1: Write failing tests:**

```python
def test_settlement_t_plus_1_over_weekend(gs2033):
    assert settlement_date(gs2033, date(2025,3,14), WEEKEND_ONLY) == date(2025,3,17)

def test_accrued_icma_quarter_period():
    t = make(issue=date(2023,7,24), maturity=date(2033,7,24), f=2, c="0.0718", dc=DayCount.ACT_ACT_ICMA)
    p = project(t, date(2024,4,24), WEEKEND_ONLY)
    assert p.accrued == Decimal("1.795")
    assert p.exponents[0] == Decimal(91) / Decimal(182) and p.base == 2

def test_accrued_sebi_leap_period():
    t = make(issue=date(2023,6,1), maturity=date(2028,6,1), f=1, c="0.10", dc=DayCount.ACT_ACT_SEBI,
             yc=YieldConvention.XIRR)
    p = project(t, date(2023,12,1), WEEKEND_ONLY)
    assert p.accrued == Decimal("5.0")
    assert p.exponents[0] == Decimal((date(2024,6,3) - date(2023,12,1)).days) / 365  # 2024-06-01 is Sat → paid Mon

def test_on_coupon_date_accrued_zero_and_coupon_excluded(gs2033):
    p = project(gs2033, date(2024,1,24), WEEKEND_ONLY)
    assert p.accrued == 0 and len(p.amounts) == 19 and p.exponents[0] == 1

def test_ex_coupon_window():                       # Review Focus 3
    t = make(issue=date(2023,7,24), maturity=date(2033,7,24), f=2, c="0.0718",
             dc=DayCount.ACT_ACT_ICMA, ex_coupon_days=15)
    p = project(t, date(2024,7,15), WEEKEND_ONLY)
    assert close(p.accrued, -(Decimal("7.18") * Decimal(9) / Decimal(364)))
    assert len(p.amounts) == 18                                   # 19 remaining, current one dropped
    assert close(p.exponents[0], 1 + Decimal(9) / Decimal(182))  # k=2 → (2-1) + w, w = remaining 9/182

@pytest.mark.parametrize("settle", [date(2023,7,23), date(2033,7,24), date(2034,1,1)])
def test_settlement_out_of_range(gs2033, settle):  # Review Focus 1
    with pytest.raises(SettlementOutOfRange):
        project(gs2033, settle, WEEKEND_ONLY)
```

- [ ] **Step 2: Run** → FAIL. **Step 3: Implement** per Design decisions 7–10. **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `feat: settlement, accrued interest, ex-coupon, projection`.

---

### Task 7: Reference pricer, yield solver, risk measures

**Files:**
- Create: `src/bondengine/pricing/__init__.py`, `src/bondengine/pricing/reference.py`
- Test: `tests/test_reference.py`

**Interfaces:**
- Consumes: `Projection`, `project`, `YieldNotFound`.
- Produces: constants `Y_MIN = Decimal("-0.10")`, `Y_MAX = Decimal("5")` (precision comes from `bondengine.precision.engine_context()`); `dirty_price(proj: Projection, y: Decimal) -> Decimal`; `solve_yield(proj: Projection, dirty: Decimal) -> Decimal`; `risk_measures(proj: Projection, y: Decimal) -> RiskMeasures`; `price_from_yield(term, settle, y, cal) -> PricingResult`; `price_from_clean(term, settle, clean, cal) -> PricingResult`.

- [ ] **Step 1: Write failing tests:**

```python
def test_par_bond_on_coupon_date_prices_at_100(gs2033):
    r = price_from_yield(gs2033, date(2023,7,24), Decimal("0.0718"), WEEKEND_ONLY)
    assert abs(r.clean_price - 100) < Decimal("1e-25")

def test_zero_coupon_closed_form():
    t = make(issue=date(2024,1,1), maturity=date(2026,1,1), f=2, c="0", dc=DayCount.ACT_ACT_ICMA)
    r = price_from_yield(t, date(2024,1,1), Decimal("0.08"), WEEKEND_ONLY)
    assert abs(r.dirty_price - Decimal("85.4804191")) < Decimal("1e-6")

def test_risk_two_year_annual_par_bond():
    t = make(issue=date(2024,1,1), maturity=date(2026,1,1), f=1, c="0.10", dc=DayCount.ACT_ACT_ICMA)
    k = price_from_yield(t, date(2024,1,1), Decimal("0.10"), WEEKEND_ONLY).risk
    tol = Decimal("1e-7")
    assert abs(k.macaulay_duration - Decimal("1.9090909")) < tol
    assert abs(k.modified_duration - Decimal("1.7355372")) < tol
    assert abs(k.convexity - Decimal("4.6581518")) < tol      # = 6200/1331
    assert abs(k.dv01 - Decimal("0.017355372")) < tol
    assert abs(k.price_yield_elasticity - Decimal("-0.17355372")) < tol

def test_clean_price_round_trip(gs2033):
    r = price_from_clean(gs2033, date(2023,7,24), Decimal("100"), WEEKEND_ONLY)
    assert abs(r.yield_ - Decimal("0.0718")) < Decimal("1e-25")

@pytest.mark.parametrize("clean", ["0", "-5", "1000000"])
def test_unreachable_price_raises(gs2033, clean):   # Review Focus 2
    with pytest.raises(YieldNotFound):
        price_from_clean(gs2033, date(2024,4,24), Decimal(clean), WEEKEND_ONLY)
```

- [ ] **Step 2: Run** → FAIL. **Step 3: Implement** per Design decisions 11–13. Initial guess for the solver: `0.07`, clamped into the bracket (the safeguarded Newton converges in ~6–8 steps from there; a smarter guess saves little and needs term-sheet data the solver does not take). **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `feat: Decimal reference pricer, safeguarded Newton solver, risk`.

---

### Task 8: Invariant suite and QuantLib cross-validation

**Files:**
- Create: `tests/strategies.py`, `tests/test_invariants.py`, `tests/test_quantlib_parity.py`

**Interfaces:**
- Consumes: everything from Tasks 3–7.
- Produces (`strategies.py`): `term_sheets()` Hypothesis strategy (every `DayCount`, frequencies {1,2,4,12}, issue 2015–2030, tenor 1–30 y, coupon `st.decimals(0, "0.15", places=4)`, random `end_of_month`, `ex_coupon_days ∈ {0, 1, 15}`, both yield conventions, optional single amortization on a schedule date); `settled_bonds()` → `(term, settle)` with settle uniformly inside `[issue, maturity)`; `yields()` → `st.decimals("-0.02", "0.40", places=6)`; `regular_bonds_for_quantlib()` (ICMA or 30/360-BOND, maturity day ≤ 28, issue exactly n periods before maturity, unadjusted, no ex-coupon, no amortization).

- [ ] **Step 1: Write `tests/test_invariants.py`** — each a `@given` test over `settled_bonds()` (and `yields()` where needed):
  1. `test_yield_price_round_trip`: `|solve_yield(p, dirty_price(p, y)) − y| < 1e-20`.
  2. `test_price_strictly_decreasing_in_yield`: `y1 < y2 ⇒ dirty_price(p, y1) > dirty_price(p, y2)`.
  3. `test_clean_plus_accrued_equals_dirty_exactly` (exact `==`).
  4. `test_accrued_bounds`: cum-coupon `0 ≤ accrued < current coupon`; ex-coupon `−current coupon < accrued ≤ 0`.
  5. `test_risk_signs`: `convexity > 0`, `modified_duration > 0`, `macaulay_duration ≤ years_to_maturity + 1e-12`.
  6. `test_schedule_contiguous_and_complete` (over `term_sheets()`): `p[i].accrual_end == p[i+1].accrual_start`, first start = issue, last end = maturity, every `payment_date` is a business day, `Σ principal == 100`.
  7. `test_determinism`: pricing the same input twice gives `==` results.
- [ ] **Step 2: Write `tests/test_quantlib_parity.py`** — over `regular_bonds_for_quantlib()` and `yields()`: build `ql.FixedRateBond(0, 100, schedule, [coupon], dc)` with `ql.NullCalendar()`, `ql.Unadjusted`, `ql.DateGeneration.Backward`; day counter `ql.ActualActual(ql.ActualActual.Bond, schedule)` or `ql.Thirty360(ql.Thirty360.BondBasis)`; set `ql.Settings.instance().evaluationDate = settle`. Assert `|ql.BondFunctions.cleanPrice(bond, y, dc, ql.Compounded, freq, settle) − ours.clean_price| < 1e-8` and `|bond.accruedAmount(settle) − ours.accrued| < 1e-10`. QuantLib is not a source of truth for SEBI, ACT/365F or XIRR — those are covered by Tasks 3, 6, 7 hand values.
- [ ] **Step 3: Run** `uv run pytest tests/test_invariants.py tests/test_quantlib_parity.py -v` → Expected: PASS. If a QuantLib mismatch appears, find which convention differs and write it up in `docs/ai-audit-log.md` **before** changing either side or the tolerance.
- [ ] **Step 3b: Degenerate case found while designing the invariants** — a 30/360 bond settling on the 30th when its final period ends on the 31st has `E − A = 0`, so its only remaining flow has exponent 0 and the price does not depend on yield. `solve_yield` must raise `YieldNotFound` when `P(Y_MIN) == P(Y_MAX)` (test: `make(2025-01-31, 2025-12-31, 12, 30/360-BOND, eom)` settled 2025-12-30). Property tests `assume` at least one flow with `amount > 0` and `exponent > 0`; Task 9's batch solver returns `NaN`/`False` for the same rows. Hypothesis profiles add `suppress_health_check=[HealthCheck.too_slow]` (strategies build schedules). Whole suite must stay under 60 s with `HYPOTHESIS_PROFILE=ci` (check with `pytest --durations=10`).
- [ ] **Step 4: Commit** `test: property-based invariants and QuantLib parity`.

---

### Task 9: Vectorised batch engine with parity guarantees

**Files:**
- Create: `src/bondengine/pricing/batch.py`
- Test: `tests/test_batch.py`

**Interfaces:**
- Consumes: `Projection`, reference `dirty_price`, `solve_yield`, `risk_measures`.
- Produces: `CashflowMatrix(amounts: np.ndarray, exponents: np.ndarray, base: np.ndarray, accrued: np.ndarray)` (shapes `(N,M)`, `(N,M)`, `(N,)`, `(N,)`, float64, zero-padded); `build_matrix(projs: Sequence[Projection]) -> CashflowMatrix`; `batch_dirty_price(m: CashflowMatrix, y: np.ndarray) -> np.ndarray`; `batch_solve_yield(m: CashflowMatrix, dirty: np.ndarray) -> tuple[np.ndarray, np.ndarray]` (yields, converged mask; unreachable → `NaN`, `False`); `batch_risk(m: CashflowMatrix, y: np.ndarray) -> dict[str, np.ndarray]` with keys `macaulay_duration, modified_duration, convexity, dv01, price_yield_elasticity`.

- [ ] **Step 0:** move `_sensitive` from `tests/test_invariants.py` to `tests/helpers.py` as `sensitive(p) -> bool` and import it in both files.
- [ ] **Step 1: Write failing tests** (13, given in full in the Task 9 hand-off): Hypothesis price + yield parity (abs `1e-9` price, `1e-10` yield; insensitive rows must be `NaN`/`False`); Hypothesis risk parity (`1e-8` per key); zero padding and float64 dtypes; bit-identical rerun; unreachable / zero / `NaN` / `inf` prices → `NaN`/`False` (unreachable built as `2·P(Y_MIN)+1` and `P(Y_MAX)/2`, never a magic number: a 100y monthly 15% bond prices at 9.2e6 at Y_MIN, so `1e6` is reachable); domain-edge prices solve to exactly `Y_MIN`/`Y_MAX`; one insensitive row mixed with normal rows; 100-year monthly bonds at `Y_MIN, 0, 0.07, Y_MAX` with *relative* price parity `1e-12` (absolute `1e-9` is impossible at 9e6 in float64); wrong-shape inputs raise `ValueError`; empty batch.
- [ ] **Step 2: Run** → FAIL. **Step 3: Implement.** `Y_MIN/Y_MAX` = `float()` of the reference constants (one source of truth). Price: `(m.amounts * (1 + y[:,None]/m.base[:,None]) ** (-m.exponents)).sum(axis=1)`. Every public function checks `y.shape == m.base.shape` (a length-1 array would broadcast silently). Solver: up front `p_lo = P(Y_MIN)`, `p_hi = P(Y_MAX)`; solvable rows are `isfinite(dirty) & (p_lo > p_hi) & (p_hi <= dirty <= p_lo)`; `dirty == p_lo` → `Y_MIN`, `== p_hi` → `Y_MAX`, both converged. Others start at 0.07 with `lo, hi` arrays; each iteration `f = P(y) − dirty`, `f'`; shrink bracket by sign of `f`; Newton candidate, bisect where it leaves `(lo, hi)` or `f' == 0`; a row converges when `f == 0` or `|Δy| < 1e-13`; iterate only on active rows; after 100 iterations unconverged rows are `NaN`/`False`. Prototype measured: max 30 iterations, 10k × 1,200-flow solve in 0.7 s. **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `feat: vectorised batch pricer and solver with reference parity`.

---

### Task 10: Zero-curve pricing and z-spread

**Files:**
- Create: `src/bondengine/pricing/curve.py`, `data/sample/curve.csv` (columns `t_years,zero_rate`; 11 pillars 0.25…30 y, rates 0.064–0.072, continuously compounded, illustrative)
- Modify: `src/bondengine/errors.py` (add `SpreadNotFound(BondEngineError)`)
- Test: `tests/test_curve.py` (26 tests, given in full in the Task 10 hand-off)

**Interfaces:**
- Consumes: `project` (amounts, payment dates, accrued), `engine_context`.
- Produces: `Z_MIN = Decimal("-0.10")`, `Z_MAX = Decimal("5")`; frozen `ZeroCurve(pillars: tuple[tuple[Decimal, Decimal], ...])` — constructor raises `ValueError` unless pillars is a non-empty tuple of `(t, r)` pairs of finite `Decimal`s with `t > 0` strictly increasing; `zero_rate(t: Decimal) -> Decimal` (`ValueError` for non-Decimal, non-finite or negative `t`); `discount(t) = exp(−r(t)·t)`; `price_from_curve(term, settle, curve, cal, z_spread: Decimal = Decimal(0)) -> Decimal` (dirty); `solve_z_spread(term, settle, clean: Decimal, curve, cal) -> Decimal` (raises `SpreadNotFound` for clean ≤ 0, non-finite, or unreachable).

- [ ] **Step 1: Write failing tests:** interpolation linear in `r·t`, exact pillars, flat extrapolation both ends, `discount = exp(−rt)`, piecewise-flat forwards, 11 invalid curves, 3 bad times, flat `ln(1.07)` curve equals XIRR price at 7% (`1e-25`) and gives z = 0 for the XIRR clean price, z is a parallel shift of the curve, Hypothesis z round trip (`1e-20`) and strict monotonicity, unreachable / zero / negative / NaN / inf / float clean → `SpreadNotFound`, domain-edge prices solve to exactly `Z_MIN`/`Z_MAX` (settle on issue date so accrued = 0 — at `Z_MAX` a mid-period clean price goes negative), `data/sample/curve.csv` builds a valid curve.
- [ ] **Step 2: Run** → FAIL. **Step 3: Implement** per Design decision 15. Curve time `tᵢ = (payment_dateᵢ − settle).days / 365` (ACT/365F to the **payment** date, exactly XIRR's exponent). `P(z) = Σ aᵢ · DF(tᵢ) · qⁿⁱ` with `q = exp(−z/365)` and `nᵢ` the integer day count: one `exp` per solver step and integer powers instead of one `exp` per flow. `DF(tᵢ)` computed once per solve. Solver = the reference pattern (bracket `[Z_MIN, Z_MAX]`, start 0, Newton with bisection fallback, `|Δz| < 1e-28`, 200 iterations, edges return exactly). Prototype: 5,000 random round trips with z ∈ [−5%, 50%], max error 3.6e-31; full test file 1.9 s under `ci`. **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `feat: zero-curve pricing and z-spread solver`.

---

### Task 11a: Input loading, `run` CLI, sample data

**Files:**
- Create: `src/bondengine/io.py`, `src/bondengine/cli.py`, `data/sample/termsheets.json` (8 valid bonds + 1 with day count `ACT/999`), `data/sample/quotes.csv` (27 rows: 24 good, plus unknown bond, `abc`, trade after maturity)
- Modify: `src/bondengine/domain.py` (`Rejection` gains `stage`; new `QuoteResult`), `src/bondengine/__init__.py` (`main()` → `raise SystemExit(cli.main())`, lazy import), `scripts/run_all.sh` (append the sample run)
- Test: `tests/test_io.py` (17), `tests/test_cli.py` (5) — given in full in the Task 11a hand-off

**Interfaces:**
- `Rejection(record_id: str, reason: str, stage: str)` with stage `termsheet | quote | pricing`; `QuoteResult(row_id: str, quote_type: str, result: PricingResult, z_spread: Decimal | None)`.
- `load_term_sheets(path, calendars: Mapping[str, HolidayCalendar]) -> tuple[list[TermSheet], list[Rejection]]`: `json.load(parse_float=Decimal, parse_constant=Decimal)`; unknown fields, missing required fields, non-ISO dates, unknown enum values, string numbers, unknown calendar, duplicate `bond_id` (first wins) and anything `validate_term_sheet` / `generate_schedule` raise become rejections; record id = `bond_id` or `#<index>`. Unusable file (bad JSON, top level not an array) → `ValueError`.
- `load_quotes(path, known_ids: set[str]) -> tuple[list[Quote], list[Rejection]]`: header exactly `row_id,bond_id,trade_date,quote_type,value` (else `ValueError`); blank lines skipped; per row: column count, missing/duplicate `row_id` (id `line N`), unknown bond, ISO date, `PRICE|YIELD`, `Decimal` value (catch `InvalidOperation`, not `ValueError`), finite, PRICE > 0.
- `load_curve(path) -> ZeroCurve`: all-or-nothing; any bad row → `ValueError` naming the line.
- `write_results(out_dir, results: list[QuoteResult], rejections: list[Rejection], report: dict) -> None`: `results.csv`, `rejections.csv` (`stage,record_id,reason`), `report.json` (sorted keys); LF line endings; the only place numbers are rounded (ROUND_HALF_EVEN: prices/accrued 4 dp, yield as percent 4 dp, risk 6 dp, z-spread in bp 2 dp).
- `cli.main(argv: list[str] | None = None) -> int`, subcommand `run --data DIR --out DIR [--calendars DIR]`. Prices every quote with the reference engine (each wrapped: `BondEngineError` → `pricing` rejection), z-spread vs `curve.csv` if present (failure leaves it blank, counted), then batch parity over all priced quotes. `report.json`: `input_term_sheets, valid_term_sheets, rejected_term_sheets, input_quotes, priced_quotes, rejected_quotes, z_spread_failures, curve_loaded, max_abs_price_diff, max_abs_yield_diff, batch_unconverged, parity_tolerance, parity_ok`. Exit 0 ok, 1 parity > 1e-9, 2 unusable input (nothing written).
- Prototype: 22 tests pass in 0.35 s; sample run prices 24, rejects 4, parity 1.3e-13 price / 4.4e-15 yield.

### Task 11a fixes (found in 11a verification)

- `errors.DateOutOfRange(BondEngineError, ValueError)` raised by the four out-of-range paths in `calendar.py`, so a trade date of 9999-12-31 becomes a `pricing` rejection instead of crashing the run. Tests: `test_date_overflow_is_an_engine_error`, `test_cli_extreme_trade_date_is_rejected_not_crashing`.
- `reference.is_yield_sensitive(proj) -> bool`; the CLI counts a batch row as unconverged only if it is yield-sensitive, so a YIELD quote on a bond whose price cannot depend on yield no longer fails parity. Test: `test_cli_yield_quote_on_insensitive_bond_still_passes`.

### Task 11b: XIRR fast path, synthetic portfolio, benchmark, `bench` CLI

**Files:**
- Create: `src/bondengine/synth.py`, `src/bondengine/bench.py`, `tests/test_synth.py` (4), `tests/test_bench.py` (1)
- Modify: `src/bondengine/pricing/reference.py` (`_discount_factors` XIRR path), `src/bondengine/cli.py` (`bench` subcommand), `scripts/run_all.sh` (append `bench --n 20000 --seed 7 --out out`), `tests/test_reference.py` (+1), `tests/test_cli.py` (+4)

**Measured before writing (prototype):** an XIRR 30y monthly reference solve took 381 ms (vs 8 ms STREET) because every flow paid a full fractional Decimal power per iteration. XIRR exponents are exactly `days/365`, so `q = factor^(−1/365)` and `q ** days` give the same factors (max rel diff 3.3e-31): solve drops to 27 ms. Projection build is the end-to-end bottleneck: ~2.25 ms/bond on Windows, ~0.66 ms/bond in the Linux container; `generate_schedule` is ~92% of it with no single hotspot (`add_months`, `year_fraction`, calendar rolls) — the §7 story. `n = 20000` keeps the bench at ~30 s in Docker.

**Interfaces:**
- `synth.generate_term_sheets(n: int, seed: int, as_of: date) -> list[TermSheet]`: `random.Random(seed)`; per bond: `issue = as_of − U[0, 3650] days`, `maturity = as_of + U[30, 10950] days`, `coupon = Decimal(U[0, 1500]) / 10000`, frequency / day count / yield convention uniform over all values, `end_of_month` 50/50, `ex_coupon_days` from `(0, 0, 0, 15)`, calendar `WEEKEND`, `bond_id = f"SYN{i:06d}"`. Draw order fixed (determinism).
- `bench.AS_OF = date(2026, 12, 4)`, `bench.REFERENCE_SAMPLE = 200`; `run_benchmark(n: int, seed: int) -> dict` with exactly the keys in `tests/test_bench.py`; yields from `np.random.default_rng(seed).uniform(0.0, 0.15, n)`.
- CLI `bench --n INT>=1 --seed INT --out DIR` → `benchmark.json` (sorted keys, LF), printed summary containing `bonds/s`; exit 1 if `reference_max_yield_diff` or `batch_max_yield_err` > 1e-9.

### Task 12: One-command run, README, SUBMISSION.md

**Files:**
- Create/Modify: `README.md`, `SUBMISSION.md`, `scripts/run_all.sh`
- Test: `tests/test_docs.py`

**Interfaces:**
- Consumes: outputs of Task 11 (`out/report.json`, `out/benchmark.json`), `docs/ai-audit-log.md`.

- [ ] **Step 1: Write failing test** `tests/test_docs.py` (8 tests, given in full in the Task 12 hand-off): ≤ 800 words counted strictly (`split()`, so table pipes count); the five header fields present and non-empty; Target Commit Hash a 7–40 hex SHA; the 8 template section titles present **in order**; no `TODO/TBD/FIXME/XXX/[Full Name]`-style placeholders in README or SUBMISSION; README has `docker compose up --build` in its first 800 characters and names all four `out/` files; every relative link in both docs resolves; §8 has ≥ 40 words and `docs/ai-audit-log.md` exists. Checked against a good and a deliberately broken dummy: passes / fails exactly the four planted faults. Also add `*.pdf` to `.gitignore` and `.dockerignore` (the brief PDF sits in the repo folder).
- [ ] **Step 2: Write README.md** — one-command run first; prerequisites; what the run prints and writes to `out/`; architecture diagram (term sheet → schedule → projection → reference/batch engines → results); local dev commands (`uv sync`, `uv run pytest`); input file formats; supported conventions table; known limits (no long stubs, no floating-rate notes, no inflation-linked bonds, illustrative holiday calendar).
- [ ] **Step 3: Write SUBMISSION.md** following the PDF template exactly. Content pointers: §1 the elasticity interpretation; §2 user flow (drop term sheets + quotes → one command → priced CSV) and the Decimal-vs-float trade-off; §3 CLI table/CSV outputs; §4 the unified `Σ CF (1+y/g)^−e` formulation, safeguarded Newton, matrix layout; §5 invariant list from Task 8 + Review Focus cases; §6 numbers from `benchmark.json` with environment fields; §7 bottleneck at 10× = Python schedule generation (not the NumPy kernel) → remedies: schedule cache keyed by `(bond_id, settle)`, Numba/Rust schedule builder, sharding by bond across processes, Arrow for I/O; §8 from `docs/ai-audit-log.md`. Leave the commit SHA as a placeholder until Step 6.
- [ ] **Step 4: Run** `uv run pytest -q` → all PASS.
- [ ] **Step 5: Clean-room check** — delete local images (`docker compose down --rmi all`), then time a fresh `docker compose up --build` (PowerShell: `Measure-Command { docker compose up --build }`). Expected: exit 0, under 180 s. If over, lower `bench --n` or the `ci` Hypothesis profile, not test coverage.
- [ ] **Step 6: Freeze (Sun ≤ 15:00 IST)** — a file cannot contain its own commit's SHA, so: (a) commit and push the code-complete state, call it commit A; (b) write A's SHA into the SUBMISSION.md header as "Target Commit Hash" and commit that one-line change as commit B; (c) push and submit **B's** SHA to the coordinator (B's code is identical to A's). Make the repo public or grant access. Send the coordinator: full name + roll number, "Problem 1 – High-Precision Bond Pricing Engine", repo URL, B's SHA. No pushes to that branch after this.

---

### Task 13 (stretch): Callable bonds — yield-to-call and yield-to-worst

**Files:**
- Create: `src/bondengine/pricing/workout.py`, `tests/test_workout.py` (15)
- Modify: `domain.py` (`WorkoutYield`, `QuoteResult.ytw`), `schedule.py` (call-date check), `projection.py` (`redeem_at`), `io.py` (2 columns), `cli.py` (YTW per row, `ytw_failures`, `ytw%` column), `data/sample/termsheets.json` + `quotes.csv` (CALL-860-2031, q28–q30), `tests/test_quantlib_parity.py` (+1), `tests/test_cli.py`, `tests/test_io.py`, README, SUBMISSION §4, audit log

**Decisions (prototype-verified):** calls are on coupon dates only (same rule as amortization; checked in `generate_schedule`, so an off-grid call is a `termsheet` rejection). Call price is % of **outstanding** principal: redemption at the call = `(notional − scheduled principal) × price / 100` on top of that period's coupon and scheduled principal. A call is open at `settle` iff projecting to it succeeds (already passed, or settle in its ex-coupon window → skipped). A call whose yield would be above `Y_MAX` is left out (it can never be the worst, since the maturity yield solved); a call yield below `Y_MIN` raises `YieldNotFound("call <date>: …")`. YTW tie → earlier date. Batch engine and parity are unchanged (YTM only).

**Interfaces:**
- `domain.WorkoutYield(workout_date: date, redemption_price: Decimal, yield_: Decimal)`; `QuoteResult.ytw: WorkoutYield | None = None` (last field).
- `projection.project(term, settle, cal, redeem_at: tuple[date, Decimal] | None = None)`: truncate the schedule at the period whose `accrual_end == date` (not the last); otherwise `InvalidTermSheet("redeem_at: …")`.
- `pricing.workout.yields_to_workout(term, settle, clean, cal) -> tuple[WorkoutYield, ...]` (open calls in date order, then maturity at 100) and `yield_to_worst(...) -> WorkoutYield`.
- `results.csv` gains `ytw_pct` (4 dp) and `workout_date` after `z_spread_bp`; `report.json` gains `ytw_failures`.

**Measured:** 325 tests pass (ci profile). QuantLib bond redeemed at the call: clean ≤ 1e-8, yield ≤ 1e-10 (300 examples). 1,500 synthetic callable bonds: max reprice error 2.9e-26; 232 work to a call; 89 fail honestly (call yield < −10%); before the `Y_MAX` skip, 31 more failed on calls that could never be worst. Sample: q28 104.00 → 2028-06-15 (6.4431%), q29 101.50 → 2029-06-15 (8.1122%), q30 97.00 → maturity (9.4273%).

- [ ] Write tests → fail → implement → full suite → sample run → commit `feat: yield-to-worst for callable bonds`.

### Task 14 (stretch): HTTP API

**Files:** Create `src/bondengine/api.py`; `uv add fastapi uvicorn`; Test `tests/test_api.py` with FastAPI `TestClient`.

**Interfaces:** `POST /v1/price` body `{term_sheet, trade_date | settlement_date, clean_price | yield}` → `PricingResult` JSON with Decimals as strings; 422 with the `BondEngineError` message on bad input.

- [ ] Tests: valid request matches `price_from_clean`; unreachable price → 422 with reason. Implement, run, commit `feat: pricing HTTP API`. Mention in SUBMISSION §3.

---

## Facts to verify before the defense

- Exact wording of the SEBI circular on day count (366-day basis when the period includes 29 Feb) and the holiday rule for coupon vs redemption.
- Which 30/360 variant RBI/FIMMDA use for G-secs, and the G-sec settlement cycle and shut period.
- Whether SEBI mandates XIRR for corporate-bond yield quotes on the RFQ platform.

## Defense prep (practise answering each in two minutes)

- Why Decimal for the reference and float64 for the batch engine? What is the worst-case float error and how is it bounded? (Parity tests, 1e-9 per 100.)
- Why safeguarded Newton instead of plain Newton or Brent? What happens at zero coupon, at very high yields, at negative yields?
- Walk through accrued interest on an ex-coupon settlement; why is it negative?
- Why are schedule dates computed from the maturity anchor? Show the drift bug.
- What breaks at 10× load, and what would you change first? (Show the benchmark split.)
- Live change requests to rehearse: add a new day count; add a step-up coupon; price 1 M bonds; switch settlement to T+0.
