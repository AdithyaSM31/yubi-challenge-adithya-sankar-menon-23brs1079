import itertools
from datetime import date
from decimal import Decimal

import numpy as np
import pytest
from hypothesis import given, strategies as st

from bondengine.calendar import WEEKEND_ONLY
from bondengine.domain import DayCount, YieldConvention
from bondengine.pricing.batch import (CashflowMatrix, batch_dirty_price, batch_risk,
                                      batch_solve_yield, build_matrix)
from bondengine.pricing.reference import Y_MAX, Y_MIN, dirty_price, risk_measures
from bondengine.projection import project
from conftest import make
from helpers import sensitive
from strategies import FREQS, settled_bonds, yields

LO, HI = float(Y_MIN), float(Y_MAX)
RISK_KEYS = ("macaulay_duration", "modified_duration", "convexity", "dv01", "price_yield_elasticity")


@pytest.fixture
def sample_projs():
    """Every day count x every frequency, alternating yield conventions, plus one ex-coupon settlement."""
    projs = []
    for i, (dc, f) in enumerate(itertools.product(DayCount, FREQS)):
        yc = list(YieldConvention)[i % 2]
        t = make(date(2024, 1, 15), date(2026 + i % 10, 1, 15), f, c="0.0718", dc=dc, yc=yc)
        projs.append(project(t, date(2025, 3, 3), WEEKEND_ONLY))
    ex = make(date(2024, 1, 15), date(2030, 1, 15), 2, ex_coupon_days=15)
    projs.append(project(ex, date(2025, 7, 5), WEEKEND_ONLY))      # record date 30 Jun → ex-coupon
    return projs


@pytest.fixture
def sample_matrix(sample_projs) -> CashflowMatrix:
    return build_matrix(sample_projs)


def _projs_and_yields(bonds, data):
    projs = [project(t, s, WEEKEND_ONLY) for t, s in bonds]
    ys = [data.draw(yields()) for _ in projs]
    return projs, ys, np.array([float(v) for v in ys])


@given(st.lists(settled_bonds(), min_size=1, max_size=40), st.data())
def test_batch_price_and_yield_match_reference(bonds, data):
    projs, ys, y = _projs_and_yields(bonds, data)
    m = build_matrix(projs)
    got = batch_dirty_price(m, y)
    for g, p, v in zip(got, projs, ys):
        assert abs(Decimal(g) - dirty_price(p, v)) < Decimal("1e-9")
    sens = np.array([sensitive(p) for p in projs])
    yb, ok = batch_solve_yield(m, got)
    assert ok[sens].all() and not ok[~sens].any()
    assert np.max(np.abs(yb[sens] - y[sens]), initial=0.0) < 1e-10
    assert np.isnan(yb[~sens]).all()


@given(st.lists(settled_bonds(), min_size=1, max_size=40), st.data())
def test_batch_risk_matches_reference(bonds, data):
    projs, ys, y = _projs_and_yields(bonds, data)
    r = batch_risk(build_matrix(projs), y)
    assert set(r) == set(RISK_KEYS)
    for i, (p, v) in enumerate(zip(projs, ys)):
        ref = risk_measures(p, v)
        for k in RISK_KEYS:
            assert abs(Decimal(r[k][i]) - getattr(ref, k)) < Decimal("1e-8"), k


def test_build_matrix_pads_short_rows_with_inert_zeros(sample_projs):
    m = build_matrix(sample_projs)
    assert m.amounts.shape == m.exponents.shape == (len(sample_projs), max(len(p.amounts) for p in sample_projs))
    assert m.base.shape == m.accrued.shape == (len(sample_projs),)
    assert {a.dtype for a in (m.amounts, m.exponents, m.base, m.accrued)} == {np.dtype(np.float64)}
    for i, p in enumerate(sample_projs):
        k = len(p.amounts)
        assert m.amounts[i, :k].tolist() == [float(a) for a in p.amounts]
        assert m.exponents[i, :k].tolist() == [float(e) for e in p.exponents]
        assert not m.amounts[i, k:].any() and not m.exponents[i, k:].any()
        assert m.base[i] == p.base and m.accrued[i] == float(p.accrued)


def test_batch_is_bit_identical_on_rerun(sample_projs):
    runs = []
    for _ in range(2):
        m = build_matrix(sample_projs)
        prices = batch_dirty_price(m, np.full(len(m.base), 0.07))
        y, ok = batch_solve_yield(m, prices)
        runs.append((prices.tobytes(), y.tobytes(), ok.tobytes(), batch_risk(m, y)["convexity"].tobytes()))
    assert runs[0] == runs[1]


def test_unreachable_and_non_finite_prices_flagged_not_raised(sample_matrix):   # Review Focus 2
    n = len(sample_matrix.base)
    p_lo = batch_dirty_price(sample_matrix, np.full(n, LO))
    p_hi = batch_dirty_price(sample_matrix, np.full(n, HI))
    for dirty in (p_lo * 2 + 1, p_hi / 2, np.zeros(n), np.full(n, np.nan), np.full(n, np.inf)):
        y, ok = batch_solve_yield(sample_matrix, dirty)
        assert np.isnan(y).all() and not ok.any()


def test_domain_edge_prices_solve_to_the_edges(sample_matrix):
    n = len(sample_matrix.base)
    for edge in (LO, HI):
        y, ok = batch_solve_yield(sample_matrix, batch_dirty_price(sample_matrix, np.full(n, edge)))
        assert ok.all() and (y == edge).all()


def test_insensitive_row_is_flagged_while_others_solve(sample_projs):
    # 30/360 final period 30 Nov → 31 Dec, settle 30 Dec: exponent 0, price cannot depend on yield.
    t = make(date(2025, 1, 31), date(2025, 12, 31), 12, dc=DayCount.THIRTY_360_BOND, eom=True)
    m = build_matrix([*sample_projs, project(t, date(2025, 12, 30), WEEKEND_ONLY)])
    y, ok = batch_solve_yield(m, batch_dirty_price(m, np.full(len(m.base), 0.07)))
    assert ok[:-1].all() and not ok[-1] and np.isnan(y[-1])
    assert np.max(np.abs(y[:-1] - 0.07)) < 1e-10


@pytest.mark.parametrize("y", [LO, 0.0, 0.07, HI])
def test_century_monthly_bonds_keep_relative_parity(y):
    projs = [project(make(date(2025, 1, 31), date(2125, 1, 31), 12, c="0.15", dc=dc, yc=yc), date(2025, 3, 3), WEEKEND_ONLY)
             for dc in DayCount for yc in YieldConvention]
    m = build_matrix(projs)
    got = batch_dirty_price(m, np.full(len(projs), y))
    for g, p in zip(got, projs):
        ref = dirty_price(p, Decimal(repr(y)))
        assert abs(Decimal(g) - ref) <= Decimal("1e-12") * ref
    yb, ok = batch_solve_yield(m, got)
    assert ok.all() and np.max(np.abs(yb - y)) < 1e-12


def test_wrong_length_inputs_raise(sample_matrix):
    n = len(sample_matrix.base)
    for bad in (np.zeros(1), np.zeros(n + 1), np.zeros((n, 1))):
        with pytest.raises(ValueError):
            batch_dirty_price(sample_matrix, bad)
        with pytest.raises(ValueError):
            batch_solve_yield(sample_matrix, bad)
        with pytest.raises(ValueError):
            batch_risk(sample_matrix, bad)


def test_empty_batch():
    m = build_matrix([])
    assert m.amounts.shape == (0, 0) and m.base.shape == (0,)
    y, ok = batch_solve_yield(m, np.array([]))
    assert y.shape == ok.shape == (0,) and batch_dirty_price(m, np.array([])).shape == (0,)
