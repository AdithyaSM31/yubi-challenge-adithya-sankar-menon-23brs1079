import json

from bondengine.bench import run_benchmark

TIMINGS = ("schedule_build_s", "matrix_build_s", "batch_price_s", "batch_yield_s", "batch_risk_s")
KEYS = {"n", "seed", "as_of", *TIMINGS, "bonds_per_s_price", "bonds_per_s_yield", "batch_unsolvable",
        "batch_max_yield_err", "reference_sample", "reference_p50_us", "reference_p99_us",
        "reference_max_yield_diff", "total_cash_flows", "matrix_shape", "python", "numpy", "cpu_count", "platform"}


def test_run_benchmark_small():
    r = run_benchmark(300, 7)
    assert set(r) == KEYS
    assert r["n"] == 300 and r["seed"] == 7 and r["matrix_shape"][0] == 300
    assert all(r[k] > 0 for k in TIMINGS) and r["bonds_per_s_price"] > 0 and r["bonds_per_s_yield"] > 0
    assert r["batch_unsolvable"] == 0 and r["batch_max_yield_err"] < 1e-9
    assert r["reference_sample"] == 200 and 0 < r["reference_p50_us"] <= r["reference_p99_us"]
    assert r["reference_max_yield_diff"] < 1e-9
    json.dumps(r)                                   # every value is JSON-serialisable
