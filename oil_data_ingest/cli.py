"""CLI entrypoints for ingest jobs."""

from __future__ import annotations

import argparse
import logging
from datetime import date
from pathlib import Path

from oil_data_ingest.jlc.pipeline import run_jlc_cracks_fetch
from oil_data_ingest.sunsirs.catalog import load_or_build_product_dim
from oil_data_ingest.sunsirs.dj_pipeline import run_sunsirs_dj_backfill
from oil_data_ingest.sunsirs.history_plot import plot_benchmark_history
from oil_data_ingest.sunsirs.pipeline import run_sunsirs_fetch
from oil_data_ingest.sunsirs.validate import compare_daily_vs_history


def main_sunsirs(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        description=(
            "Fetch SunSirs spot prices into data/processed/sunsirs/prices.parquet "
            "(multi-product table)."
        )
    )
    parser.add_argument(
        "--config",
        type=Path,
        default=None,
        help="Path to sunsirs.yaml (default: config/sunsirs.yaml)",
    )
    parser.add_argument(
        "--product",
        action="append",
        dest="products",
        default=None,
        help="Product key from config (repeatable). Default: enabled products only.",
    )
    parser.add_argument(
        "--all",
        action="store_true",
        dest="all_configured",
        help="Fetch every product listed in config (ignores enabled flags).",
    )
    parser.add_argument(
        "--raw",
        action="store_true",
        help="Also write raw HTML under data/raw/sunsirs/ (debug only; off by default).",
    )
    args = parser.parse_args(argv)

    summary = run_sunsirs_fetch(
        config_path=args.config,
        products=args.products,
        all_configured=args.all_configured,
        save_raw=args.raw,
    )
    print(f"wrote {summary['prices_path']}")
    print(f"rows_total={summary['rows_total']} upsert={summary['upsert']}")
    for product, n in summary["products"].items():
        print(f"  {product}: {n} row(s) from page")
    for warn in summary.get("warnings") or []:
        print(f"WARN: {warn}")
    for fail in summary.get("failures") or []:
        print(
            f"FAIL: {fail['product']} id={fail.get('source_id')} "
            f"url={fail.get('url')} — {fail.get('error')}"
        )


def main_sunsirs_dj_backfill(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        description=(
            "Backfill SunSirs / 100ppi benchmark history from https://www.100ppi.com/dj/ "
            "into data/processed/sunsirs/benchmark_history.parquet. "
            "Does not modify the daily prices.parquet."
        )
    )
    parser.add_argument(
        "--config",
        type=Path,
        default=None,
        help="Path to sunsirs.yaml (default: config/sunsirs.yaml)",
    )
    parser.add_argument(
        "--ppid",
        type=int,
        nargs="+",
        default=None,
        help="Explicit 100ppi product id(s), e.g. --ppid 882",
    )
    parser.add_argument(
        "--product",
        action="append",
        dest="products",
        default=None,
        help="Product key from config (repeatable). Default: enabled products.",
    )
    parser.add_argument(
        "--all",
        action="store_true",
        dest="all_configured",
        help="Backfill every product listed in config (ignores enabled flags).",
    )
    parser.add_argument(
        "--start",
        type=date.fromisoformat,
        default=None,
        help="Inclusive start date YYYY-MM-DD (default: config backfill.default_start).",
    )
    parser.add_argument(
        "--end",
        type=date.fromisoformat,
        default=None,
        help="Inclusive end date YYYY-MM-DD (default: yesterday).",
    )
    parser.add_argument(
        "--pause",
        type=float,
        default=None,
        help="Seconds between requests (default: config backfill.pause_s, usually 2).",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Fetch and upsert in memory but do not write parquet.",
    )
    parser.add_argument(
        "-v",
        "--verbose",
        action="store_true",
        help="Log each 60-day window.",
    )
    args = parser.parse_args(argv)

    logging.basicConfig(
        level=logging.INFO if args.verbose else logging.WARNING,
        format="%(asctime)s %(levelname)s %(message)s",
    )

    summary = run_sunsirs_dj_backfill(
        config_path=args.config,
        products=args.products,
        ppids=args.ppid,
        all_configured=args.all_configured,
        start=args.start,
        end=args.end,
        pause=args.pause,
        dry_run=args.dry_run,
    )
    print(f"wrote {summary['history_path']} (dry_run={summary['dry_run']})")
    if summary.get("product_dim_path"):
        print(f"product_dim={summary['product_dim_path']}")
    print(
        f"window={summary['start']}->{summary['end']} "
        f"rows_fetched={summary['rows_fetched']} rows_total={summary['rows_total']} "
        f"upsert={summary['upsert']}"
    )
    for label, n in summary["ppids"].items():
        print(f"  {label}: {n} row(s) fetched")
    for fail in summary.get("failures") or []:
        print(
            f"FAIL: {fail['product']} ppid={fail.get('ppid')} — {fail.get('error')}"
        )


def main_sunsirs_product_dim(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        description=(
            "Rebuild SunSirs product dimension parquet from the catalog CSV "
            "plus product_key mapping in sunsirs.yaml."
        )
    )
    parser.add_argument("--config", type=Path, default=None)
    args = parser.parse_args(argv)
    dim, path = load_or_build_product_dim(config_path=args.config, write=True)
    mapped = int(dim["product_key"].notna().sum())
    print(f"wrote {path} rows={len(dim)} mapped_product_keys={mapped}")


def main_sunsirs_validate(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        description=(
            "Compare overlapping dates: daily prices.parquet vs "
            "benchmark_history.parquet (same ppid/date should match)."
        )
    )
    parser.add_argument("--config", type=Path, default=None)
    parser.add_argument(
        "--atol",
        type=float,
        default=0.01,
        help="Absolute tolerance for price match (default 0.01 RMB/mt).",
    )
    parser.add_argument(
        "--show-mismatches",
        type=int,
        default=20,
        help="Print up to N mismatch rows (0 to suppress).",
    )
    parser.add_argument(
        "--plot",
        action="store_true",
        help="Write an interactive Plotly HTML comparing daily vs history.",
    )
    parser.add_argument(
        "--plot-out",
        type=Path,
        default=None,
        help=(
            "HTML path for --plot "
            "(default: data/processed/sunsirs/overlap_validation.html)."
        ),
    )
    args = parser.parse_args(argv)
    config = None
    if args.config is not None:
        from oil_data_ingest.sunsirs.pipeline import load_config

        config = load_config(args.config)
    result = compare_daily_vs_history(config=config, atol=args.atol)

    print(
        f"overlap={result['overlap_rows']} matched={result['matched_rows']} "
        f"mismatches={result['mismatch_rows']}"
    )
    for product, stats in sorted(result["by_product"].items()):
        print(
            f"  {product}: overlap={stats['overlap']} "
            f"mismatches={stats['mismatches']}"
        )
    mismatches = result["mismatches"]
    if args.show_mismatches and not mismatches.empty:
        cols = [
            c
            for c in (
                "product",
                "ppid",
                "date",
                "daily_price",
                "history_price",
                "abs_diff",
            )
            if c in mismatches.columns
        ]
        print(mismatches[cols].head(args.show_mismatches).to_string(index=False))

    if args.plot:
        from oil_data_ingest.paths import resolve_under_repo
        from oil_data_ingest.sunsirs.validate import plot_overlap_comparison

        out = args.plot_out or resolve_under_repo(
            "data/processed/sunsirs/overlap_validation.html"
        )
        path = plot_overlap_comparison(result, out_path=out)
        print(f"plot={path}")


def main_sunsirs_history_plot(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        description=(
            "Plot full 100ppi /dj/ benchmark history "
            "(data/processed/sunsirs/benchmark_history.parquet) as interactive HTML."
        )
    )
    parser.add_argument("--config", type=Path, default=None)
    parser.add_argument(
        "--out",
        type=Path,
        default=None,
        help="HTML path (default: data/processed/sunsirs/benchmark_history.html).",
    )
    args = parser.parse_args(argv)

    from oil_data_ingest.paths import resolve_under_repo
    from oil_data_ingest.sunsirs.pipeline import load_config

    config = load_config(args.config) if args.config else load_config()
    out = args.out or resolve_under_repo(
        "data/processed/sunsirs/benchmark_history.html"
    )
    path = plot_benchmark_history(out_path=out, config=config)
    print(f"plot={path}")


def main_jlc_cracks(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        description=(
            "Fetch China BBG fuels series (cracks, export arb, guided) into "
            "data/processed/jlc/cracks.parquet"
        )
    )
    parser.add_argument(
        "--config",
        type=Path,
        default=None,
        help="Path to jlc_cracks.yaml (default: config/jlc_cracks.yaml)",
    )
    parser.add_argument(
        "--backfill-days",
        type=int,
        default=None,
        help="Override first-fill lookback (default from config, usually 365)",
    )
    parser.add_argument(
        "--lookback-days",
        type=int,
        default=None,
        help="Override refresh lookback when store already has rows",
    )
    args = parser.parse_args(argv)

    summary = run_jlc_cracks_fetch(
        config_path=args.config,
        backfill_days=args.backfill_days,
        lookback_days=args.lookback_days,
    )
    print(f"wrote {summary['cracks_path']}")
    print(
        f"window={summary['window']} {summary['start']}->{summary['end']} "
        f"session={summary['session']} rows_total={summary['rows_total']} "
        f"upsert={summary['upsert']}"
    )
    groups = summary.get("groups") or {}
    if groups:
        print(f"groups={groups}")
    for product, n in summary["products"].items():
        print(f"  {product}: {n} row(s) from Bloomberg")


if __name__ == "__main__":
    main_sunsirs()
