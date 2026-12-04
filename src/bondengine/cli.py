from __future__ import annotations

import argparse
import json
import sys
from decimal import ROUND_HALF_EVEN, Decimal
from pathlib import Path

import numpy as np

from bondengine.bench import run_benchmark

from bondengine.calendar import load_calendars
from bondengine.domain import Projection, QuoteResult, Rejection
from bondengine.errors import BondEngineError, SpreadNotFound
from bondengine.io import load_curve, load_quotes, load_term_sheets, write_results
from bondengine.precision import engine_context
from bondengine.pricing.batch import batch_dirty_price, batch_solve_yield, build_matrix
from bondengine.pricing.curve import solve_z_spread
from bondengine.pricing.reference import is_yield_sensitive, price_from_clean, price_from_yield
from bondengine.pricing.workout import yield_to_worst
from bondengine.projection import project, settlement_date

_PARITY_TOLERANCE = 1e-9


def _run_cmd(args: argparse.Namespace) -> int:
    data_dir = Path(args.data)
    out_dir = Path(args.out)
    cal_dir = Path(args.calendars)

    try:
        calendars = load_calendars(cal_dir)
        terms, ts_rejections = load_term_sheets(data_dir / "termsheets.json", calendars)
        term_map = {t.bond_id: t for t in terms}
        quotes, q_rejections = load_quotes(data_dir / "quotes.csv", set(term_map))
        curve_path = data_dir / "curve.csv"
        curve = load_curve(curve_path) if curve_path.exists() else None
    except (OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    results: list[QuoteResult] = []
    projs: list[Projection] = []
    pricing_rejections: list[Rejection] = []
    z_spread_failures = 0
    ytw_failures = 0

    with engine_context():
        for q in quotes:
            term = term_map[q.bond_id]
            cal = calendars[term.calendar]
            try:
                settle = settlement_date(term, q.trade_date, cal)
                if q.quote_type == "PRICE":
                    res = price_from_clean(term, settle, q.value, cal)
                else:
                    res = price_from_yield(term, settle, q.value, cal)
                proj = project(term, settle, cal)
            except BondEngineError as exc:
                pricing_rejections.append(
                    Rejection(
                        record_id=q.row_id,
                        reason=f"{type(exc).__name__}: {exc}",
                        stage="pricing",
                    )
                )
                continue

            z_spread: Decimal | None = None
            if curve is not None:
                try:
                    z_spread = solve_z_spread(term, settle, res.clean_price, curve, cal)
                except SpreadNotFound:
                    z_spread = None
                    z_spread_failures += 1

            ytw = None
            try:
                ytw = yield_to_worst(term, settle, res.clean_price, cal)
            except BondEngineError:
                ytw = None
                ytw_failures += 1

            results.append(
                QuoteResult(
                    row_id=q.row_id,
                    quote_type=q.quote_type,
                    result=res,
                    z_spread=z_spread,
                    ytw=ytw,
                )
            )
            projs.append(proj)

        if results:
            matrix = build_matrix(projs)
            ref_yields = np.array([float(qr.result.yield_) for qr in results], dtype=np.float64)
            ref_dirty = np.array(
                [float(qr.result.dirty_price) for qr in results], dtype=np.float64
            )
            batch_prices = batch_dirty_price(matrix, ref_yields)
            batch_yields, converged = batch_solve_yield(matrix, ref_dirty)
            batch_unconverged = sum(
                1 for ok, p in zip(converged, projs) if not ok and is_yield_sensitive(p)
            )

            max_price_diff = max(
                (
                    abs(Decimal(float_p) - qr.result.dirty_price)
                    for float_p, qr in zip(batch_prices, results)
                ),
                default=Decimal(0),
            )
            max_yield_diff = max(
                (
                    abs(Decimal(float_y) - qr.result.yield_)
                    for float_y, ok, qr in zip(batch_yields, converged, results)
                    if ok
                ),
                default=Decimal(0),
            )
            max_abs_price_diff = float(max_price_diff)
            max_abs_yield_diff = float(max_yield_diff)
        else:
            batch_unconverged = 0
            max_abs_price_diff = 0.0
            max_abs_yield_diff = 0.0

    parity_ok = (
        batch_unconverged == 0
        and max_abs_price_diff < _PARITY_TOLERANCE
        and max_abs_yield_diff < _PARITY_TOLERANCE
    )

    report: dict[str, object] = {
        "input_term_sheets": len(terms) + len(ts_rejections),
        "valid_term_sheets": len(terms),
        "rejected_term_sheets": len(ts_rejections),
        "input_quotes": len(quotes) + len(q_rejections),
        "priced_quotes": len(results),
        "rejected_quotes": len(q_rejections) + len(pricing_rejections),
        "z_spread_failures": z_spread_failures,
        "ytw_failures": ytw_failures,
        "curve_loaded": curve is not None,
        "max_abs_price_diff": max_abs_price_diff,
        "max_abs_yield_diff": max_abs_yield_diff,
        "batch_unconverged": batch_unconverged,
        "parity_tolerance": _PARITY_TOLERANCE,
        "parity_ok": parity_ok,
    }

    all_rejections = [*ts_rejections, *q_rejections, *pricing_rejections]
    write_results(out_dir, results, all_rejections, report)

    print(f"{'row':<6} {'bond':<16} {'type':<6} {'clean':>10} {'yield%':>9} {'ytw%':>9} {'mod_dur':>9} {'z_bp':>9}")
    with engine_context():
        q4 = Decimal("0.0001")
        q6 = Decimal("0.000001")
        q2 = Decimal("0.01")
        for qr in results:
            r = qr.result
            clean_s = str(r.clean_price.quantize(q4, rounding=ROUND_HALF_EVEN))
            yield_s = str((r.yield_ * Decimal(100)).quantize(q4, rounding=ROUND_HALF_EVEN))
            ytw_s = (
                "-"
                if qr.ytw is None
                else str((qr.ytw.yield_ * Decimal(100)).quantize(q4, rounding=ROUND_HALF_EVEN))
            )
            dur_s = str(r.risk.modified_duration.quantize(q6, rounding=ROUND_HALF_EVEN))
            z_s = (
                "-"
                if qr.z_spread is None
                else str((qr.z_spread * Decimal(10000)).quantize(q2, rounding=ROUND_HALF_EVEN))
            )
            print(
                f"{qr.row_id:<6} {r.bond_id:<16} {qr.quote_type:<6} "
                f"{clean_s:>10} {yield_s:>9} {ytw_s:>9} {dur_s:>9} {z_s:>9}"
            )

    status = "OK" if parity_ok else "FAIL"
    print(
        f"priced={len(results)} rejected={len(all_rejections)} "
        f"parity: max_price_diff={max_abs_price_diff:.2e} "
        f"max_yield_diff={max_abs_yield_diff:.2e} {status}"
    )
    return 0 if parity_ok else 1


def _positive_int(raw: str) -> int:
    try:
        val = int(raw)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"invalid integer value: {raw!r}") from exc
    if val < 1:
        raise argparse.ArgumentTypeError(f"must be >= 1 (got {val})")
    return val


def _bench_cmd(args: argparse.Namespace) -> int:
    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    report = run_benchmark(args.n, args.seed)
    with (out_dir / "benchmark.json").open("w", encoding="utf-8", newline="\n") as fh:
        fh.write(json.dumps(report, indent=2, sort_keys=True) + "\n")

    print(
        f"bench n={report['n']} seed={report['seed']} "
        f"price={report['bonds_per_s_price']:.0f} bonds/s "
        f"yield={report['bonds_per_s_yield']:.0f} bonds/s "
        f"ref_p50={report['reference_p50_us']:.1f}us "
        f"max_err={report['batch_max_yield_err']:.2e}"
    )
    if (
        float(report["reference_max_yield_diff"]) > _PARITY_TOLERANCE  # type: ignore[arg-type]
        or float(report["batch_max_yield_err"]) > _PARITY_TOLERANCE  # type: ignore[arg-type]
    ):
        return 1
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="bondengine")
    sub = parser.add_subparsers(dest="command", required=True)

    run_p = sub.add_parser("run", help="Price quotes against term sheets and optional curve")
    run_p.add_argument("--data", required=True, help="Directory with termsheets.json, quotes.csv, optional curve.csv")
    run_p.add_argument("--out", required=True, help="Output directory")
    run_p.add_argument("--calendars", default="data/calendars", help="Holiday calendars directory")

    bench_p = sub.add_parser("bench", help="Benchmark batch and reference pricing on synthetic bonds")
    bench_p.add_argument("--n", type=_positive_int, required=True, help="Number of synthetic bonds (>= 1)")
    bench_p.add_argument("--seed", type=int, default=7, help="Random seed")
    bench_p.add_argument("--out", required=True, help="Output directory")

    args = parser.parse_args(argv)
    if args.command == "run":
        return _run_cmd(args)
    if args.command == "bench":
        return _bench_cmd(args)
    return 2
