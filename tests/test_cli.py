import csv
import json
import shutil
from collections import Counter
from pathlib import Path

import pytest

from bondengine.cli import main

REPO = Path(__file__).resolve().parents[1]
SAMPLE = REPO / "data" / "sample"
CALS = REPO / "data" / "calendars"


def _run(data, out):
    return main(["run", "--data", str(data), "--out", str(out), "--calendars", str(CALS)])


def test_cli_run_on_sample(tmp_path, capsys):
    assert _run(SAMPLE, tmp_path) == 0
    report = json.loads((tmp_path / "report.json").read_text(encoding="utf-8"))
    assert report["rejected_term_sheets"] == 1 and report["rejected_quotes"] == 3
    assert report["priced_quotes"] == report["input_quotes"] - 3 > 0
    assert report["max_abs_price_diff"] < 1e-9 and report["max_abs_yield_diff"] < 1e-9
    assert report["batch_unconverged"] == 0 and report["parity_ok"] is True
    with (tmp_path / "results.csv").open(encoding="utf-8", newline="") as fh:
        rows = list(csv.DictReader(fh))
    assert len(rows) == report["priced_quotes"] and all(r["z_spread_bp"] for r in rows)
    assert report["ytw_failures"] == 0 and all(r["ytw_pct"] and r["workout_date"] for r in rows)
    workout = {r["row_id"]: r["workout_date"] for r in rows}
    assert (workout["q28"], workout["q29"], workout["q30"]) == ("2028-06-15", "2029-06-15", "2031-06-15")
    assert all(float(r["ytw_pct"]) <= float(r["yield_pct"]) for r in rows)
    with (tmp_path / "rejections.csv").open(encoding="utf-8", newline="") as fh:
        stages = Counter(r["stage"] for r in csv.DictReader(fh))
    assert stages == {"termsheet": 1, "quote": 2, "pricing": 1}
    assert "parity" in capsys.readouterr().out


def test_cli_run_is_deterministic(tmp_path):
    assert _run(SAMPLE, tmp_path / "a") == 0 and _run(SAMPLE, tmp_path / "b") == 0
    for name in ("results.csv", "rejections.csv", "report.json"):
        assert (tmp_path / "a" / name).read_bytes() == (tmp_path / "b" / name).read_bytes()


def test_cli_without_curve_leaves_z_blank(tmp_path):
    data = tmp_path / "data"
    data.mkdir()
    for name in ("termsheets.json", "quotes.csv"):
        shutil.copy(SAMPLE / name, data / name)
    assert _run(data, tmp_path / "out") == 0
    with (tmp_path / "out" / "results.csv").open(encoding="utf-8", newline="") as fh:
        assert all(r["z_spread_bp"] == "" for r in csv.DictReader(fh))
    assert json.loads((tmp_path / "out" / "report.json").read_text(encoding="utf-8"))["curve_loaded"] is False


def test_cli_missing_input_returns_2(tmp_path, capsys):
    assert _run(tmp_path, tmp_path / "out") == 2
    assert "error" in capsys.readouterr().err
    assert not (tmp_path / "out").exists()


def test_cli_bad_calendar_dir_returns_2(tmp_path):
    assert main(["run", "--data", str(SAMPLE), "--out", str(tmp_path), "--calendars", str(tmp_path / "nope")]) == 2


def test_cli_extreme_trade_date_is_rejected_not_crashing(tmp_path):
    data = tmp_path / "data"
    data.mkdir()
    shutil.copy(SAMPLE / "termsheets.json", data / "termsheets.json")
    (data / "quotes.csv").write_text(
        "row_id,bond_id,trade_date,quote_type,value\n"
        "q1,ZCB-2028,9999-12-31,PRICE,95.0\n",
        encoding="utf-8",
    )
    out = tmp_path / "out"
    assert _run(data, out) == 0
    with (out / "rejections.csv").open(encoding="utf-8", newline="") as fh:
        rows = list(csv.DictReader(fh))
    assert any(r["stage"] == "pricing" and r["record_id"] == "q1" for r in rows)


def test_cli_yield_quote_on_insensitive_bond_still_passes(tmp_path):
    data = tmp_path / "data"
    data.mkdir()
    (data / "termsheets.json").write_text(
        json.dumps([
            {
                "bond_id": "BON30",
                "issue_date": "2025-01-31",
                "maturity_date": "2025-12-31",
                "coupon_rate": 0.07,
                "frequency": 12,
                "day_count": "30/360-BOND",
                "end_of_month": True,
                "settlement_lag": 0,
            }
        ]),
        encoding="utf-8",
    )
    (data / "quotes.csv").write_text(
        "row_id,bond_id,trade_date,quote_type,value\n"
        "q1,BON30,2025-12-30,YIELD,0.07\n",
        encoding="utf-8",
    )
    out = tmp_path / "out"
    assert _run(data, out) == 0
    report = json.loads((out / "report.json").read_text(encoding="utf-8"))
    assert report["priced_quotes"] == 1
    assert report["batch_unconverged"] == 0
    assert report["parity_ok"] is True


def test_cli_bench_writes_benchmark_json(tmp_path, capsys):
    assert main(["bench", "--n", "300", "--seed", "7", "--out", str(tmp_path)]) == 0
    r = json.loads((tmp_path / "benchmark.json").read_text(encoding="utf-8"))
    assert r["n"] == 300 and r["bonds_per_s_price"] > 0
    assert "bonds/s" in capsys.readouterr().out


@pytest.mark.parametrize("n", ["0", "-5", "abc"])
def test_cli_bench_rejects_bad_n(tmp_path, n):
    with pytest.raises(SystemExit) as exc:
        main(["bench", "--n", n, "--seed", "7", "--out", str(tmp_path)])
    assert exc.value.code == 2
