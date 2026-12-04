from __future__ import annotations

import os
import platform
import time
from datetime import date
from decimal import Decimal

import numpy as np

from bondengine.calendar import WEEKEND_ONLY
from bondengine.precision import engine_context
from bondengine.pricing.batch import (
    batch_dirty_price,
    batch_risk,
    batch_solve_yield,
    build_matrix,
)
from bondengine.pricing.reference import solve_yield
from bondengine.projection import project
from bondengine.synth import generate_term_sheets

AS_OF = date(2026, 12, 4)
REFERENCE_SAMPLE = 200


def run_benchmark(n: int, seed: int) -> dict[str, object]:
    """Run an end-to-end portfolio benchmark on n synthetic bonds."""
    with engine_context():
        terms = generate_term_sheets(n, seed, AS_OF)

        t0 = time.perf_counter()
        projs = [project(t, AS_OF, WEEKEND_ONLY) for t in terms]
        schedule_build_s = time.perf_counter() - t0

        t0 = time.perf_counter()
        matrix = build_matrix(projs)
        matrix_build_s = time.perf_counter() - t0

        y = np.random.default_rng(seed).uniform(0.0, 0.15, n)

        t0 = time.perf_counter()
        prices = batch_dirty_price(matrix, y)
        batch_price_s = time.perf_counter() - t0

        t0 = time.perf_counter()
        solved_y, ok = batch_solve_yield(matrix, prices)
        batch_yield_s = time.perf_counter() - t0

        t0 = time.perf_counter()
        batch_risk(matrix, y)
        batch_risk_s = time.perf_counter() - t0

        batch_unsolvable = int((~ok).sum())
        batch_max_yield_err = float(np.max(np.abs(solved_y[ok] - y[ok]), initial=0.0))

        conv_indices = np.flatnonzero(ok)[: min(n, REFERENCE_SAMPLE)]
        ref_times_us: list[float] = []
        ref_diffs: list[float] = []
        for idx in conv_indices:
            i = int(idx)
            proj = projs[i]
            target_dirty = Decimal(float(prices[i]))
            t_ref0 = time.perf_counter()
            ref_y = solve_yield(proj, target_dirty)
            ref_times_us.append((time.perf_counter() - t_ref0) * 1e6)
            ref_diffs.append(float(abs(Decimal(float(solved_y[i])) - ref_y)))

        if ref_times_us:
            ref_arr = np.array(ref_times_us, dtype=np.float64)
            reference_p50_us = float(np.percentile(ref_arr, 50))
            reference_p99_us = float(np.percentile(ref_arr, 99))
            reference_max_yield_diff = float(max(ref_diffs))
        else:
            reference_p50_us = 0.0
            reference_p99_us = 0.0
            reference_max_yield_diff = 0.0

        return {
            "n": int(n),
            "seed": int(seed),
            "as_of": AS_OF.isoformat(),
            "schedule_build_s": float(schedule_build_s),
            "matrix_build_s": float(matrix_build_s),
            "batch_price_s": float(batch_price_s),
            "batch_yield_s": float(batch_yield_s),
            "batch_risk_s": float(batch_risk_s),
            "bonds_per_s_price": float(n / batch_price_s) if batch_price_s > 0 else 0.0,
            "bonds_per_s_yield": float(n / batch_yield_s) if batch_yield_s > 0 else 0.0,
            "batch_unsolvable": batch_unsolvable,
            "batch_max_yield_err": batch_max_yield_err,
            "reference_sample": int(len(conv_indices)),
            "reference_p50_us": reference_p50_us,
            "reference_p99_us": reference_p99_us,
            "reference_max_yield_diff": reference_max_yield_diff,
            "total_cash_flows": int((matrix.amounts != 0).sum()),
            "matrix_shape": [int(matrix.amounts.shape[0]), int(matrix.amounts.shape[1])],
            "python": platform.python_version(),
            "numpy": np.__version__,
            "cpu_count": int(os.cpu_count() or 1),
            "platform": platform.platform(),
        }
