from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np

from bondengine.domain import Projection
from bondengine.pricing import reference

Y_MIN = float(reference.Y_MIN)
Y_MAX = float(reference.Y_MAX)

_INITIAL_GUESS = 0.07
_MAX_ITER = 100
_TOL = 1e-13


@dataclass(frozen=True)
class CashflowMatrix:
    amounts: np.ndarray    # (N, M) float64, zero-padded
    exponents: np.ndarray  # (N, M) float64, zero-padded
    base: np.ndarray       # (N,)  float64  (g: f for STREET, 1 for XIRR)
    accrued: np.ndarray    # (N,)  float64


def _validate_vector(m: CashflowMatrix, arr: np.ndarray, name: str) -> np.ndarray:
    vec = np.asarray(arr, dtype=np.float64)
    if vec.shape != m.base.shape:
        raise ValueError(f"{name}: expected shape {m.base.shape}, got {vec.shape}")
    return vec


def build_matrix(projs: Sequence[Projection]) -> CashflowMatrix:
    """Pack a sequence of Projections into zero-padded float64 arrays."""
    n = len(projs)
    m = max((len(p.amounts) for p in projs), default=0)
    amounts = np.zeros((n, m), dtype=np.float64)
    exponents = np.zeros((n, m), dtype=np.float64)
    base = np.zeros(n, dtype=np.float64)
    accrued = np.zeros(n, dtype=np.float64)

    for i, p in enumerate(projs):
        k = len(p.amounts)
        if k:
            amounts[i, :k] = [float(a) for a in p.amounts]
            exponents[i, :k] = [float(e) for e in p.exponents]
        base[i] = float(p.base)
        accrued[i] = float(p.accrued)

    return CashflowMatrix(amounts=amounts, exponents=exponents, base=base, accrued=accrued)


def batch_dirty_price(m: CashflowMatrix, y: np.ndarray) -> np.ndarray:
    """Vectorized dirty price P(y) = sum_j a_ij * (1 + y_i / g_i) ** (-e_ij)."""
    yv = _validate_vector(m, y, "y")
    if len(yv) == 0:
        return np.empty(0, dtype=np.float64)
    with np.errstate(divide="ignore", invalid="ignore"):
        factor = 1.0 + yv[:, None] / m.base[:, None]
        return (m.amounts * (factor ** (-m.exponents))).sum(axis=1)


def batch_solve_yield(m: CashflowMatrix, dirty: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Safeguarded vectorized Newton solver returning (yields, converged)."""
    dv = _validate_vector(m, dirty, "dirty")
    n = len(dv)
    if n == 0:
        return np.empty(0, dtype=np.float64), np.empty(0, dtype=bool)

    p_lo = batch_dirty_price(m, np.full(n, Y_MIN, dtype=np.float64))
    p_hi = batch_dirty_price(m, np.full(n, Y_MAX, dtype=np.float64))

    solvable = np.isfinite(dv) & (p_lo > p_hi) & (p_hi <= dv) & (dv <= p_lo)
    y_out = np.full(n, np.nan, dtype=np.float64)
    ok_out = np.zeros(n, dtype=bool)

    hit_lo = solvable & (dv == p_lo)
    hit_hi = solvable & (dv == p_hi)
    y_out[hit_lo] = Y_MIN
    ok_out[hit_lo] = True
    y_out[hit_hi] = Y_MAX
    ok_out[hit_hi] = True

    active_idx = np.flatnonzero(solvable & ~hit_lo & ~hit_hi)
    if len(active_idx) == 0:
        return y_out, ok_out

    amt = m.amounts[active_idx]
    exp = m.exponents[active_idx]
    g = m.base[active_idx]
    target = dv[active_idx]
    lo = np.full(len(active_idx), Y_MIN, dtype=np.float64)
    hi = np.full(len(active_idx), Y_MAX, dtype=np.float64)
    y = np.full(len(active_idx), min(max(_INITIAL_GUESS, Y_MIN), Y_MAX), dtype=np.float64)

    for _ in range(_MAX_ITER):
        factor = 1.0 + y / g
        pv = amt * (factor[:, None] ** (-exp))
        p = pv.sum(axis=1)
        f = p - target
        dp = (pv * (-exp / g[:, None]) / factor[:, None]).sum(axis=1)

        lo = np.where(f > 0.0, y, lo)
        hi = np.where(f < 0.0, y, hi)

        with np.errstate(divide="ignore", invalid="ignore"):
            y_newton = y - f / dp
            use_newton = (dp != 0.0) & np.isfinite(y_newton) & (y_newton > lo) & (y_newton < hi)
            y_new = np.where(use_newton, y_newton, 0.5 * (lo + hi))

        exact = f == 0.0
        y_step = np.where(exact, y, y_new)
        done = exact | (np.abs(y_new - y) < _TOL)

        if done.any():
            done_idx = active_idx[done]
            y_out[done_idx] = y_step[done]
            ok_out[done_idx] = True
            if done.all():
                break
            keep = ~done
            active_idx = active_idx[keep]
            amt = amt[keep]
            exp = exp[keep]
            g = g[keep]
            target = target[keep]
            lo = lo[keep]
            hi = hi[keep]
            y = y_step[keep]
        else:
            y = y_step

    return y_out, ok_out


def batch_risk(m: CashflowMatrix, y: np.ndarray) -> dict[str, np.ndarray]:
    """Vectorized Macaulay duration, modified duration, convexity, DV01, and elasticity."""
    yv = _validate_vector(m, y, "y")
    if len(yv) == 0:
        empty = np.empty(0, dtype=np.float64)
        return {
            "macaulay_duration": empty,
            "modified_duration": empty.copy(),
            "convexity": empty.copy(),
            "dv01": empty.copy(),
            "price_yield_elasticity": empty.copy(),
        }

    with np.errstate(divide="ignore", invalid="ignore"):
        factor = 1.0 + yv / m.base
        pv = m.amounts * (factor[:, None] ** (-m.exponents))
        p = pv.sum(axis=1)
        t = m.exponents / m.base[:, None]
        mac = (t * pv).sum(axis=1) / p
        mod = mac / factor
        conv = (pv * t * (t + 1.0 / m.base[:, None])).sum(axis=1) / (p * factor * factor)
        dv01 = mod * p / 1e4
        elasticity = -mod * yv

    return {
        "macaulay_duration": mac,
        "modified_duration": mod,
        "convexity": conv,
        "dv01": dv01,
        "price_yield_elasticity": elasticity,
    }
