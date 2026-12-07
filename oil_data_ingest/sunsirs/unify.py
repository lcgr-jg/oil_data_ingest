"""Unified reader: daily UK scrape preferred over 100ppi history."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pandas as pd

from oil_data_ingest.paths import resolve_under_repo
from oil_data_ingest.sunsirs.catalog import product_ppid_map
from oil_data_ingest.sunsirs.dj_store import load_history
from oil_data_ingest.sunsirs.pipeline import load_config
from oil_data_ingest.sunsirs.store import load_prices


def load_unified_prices(
    *,
    config: dict[str, Any] | None = None,
    prices_path: Path | None = None,
    history_path: Path | None = None,
) -> pd.DataFrame:
    """
    Union daily + history for mapped products.

    Daily rows (source='sunsirs') win on (product, date). History fills gaps
    only — backfill never overwrites a day the daily scrape already wrote.
    History rows are tagged source='100ppi_dj' and carry ppid / weekend flags.
    """
    cfg = config or load_config()
    landing = cfg.get("landing") or {}
    prices_path = prices_path or resolve_under_repo(
        landing.get("prices", "data/processed/sunsirs/prices.parquet")
    )
    history_path = history_path or resolve_under_repo(
        landing.get("history", "data/processed/sunsirs/benchmark_history.parquet")
    )

    daily = load_prices(prices_path)
    history = load_history(history_path)
    ppid_by_product = product_ppid_map(cfg)
    product_by_ppid = {v: k for k, v in ppid_by_product.items()}

    frames: list[pd.DataFrame] = []

    if not daily.empty:
        d = daily.copy()
        d["date"] = pd.to_datetime(d["date"]).dt.date
        d["ppid"] = d["product"].map(ppid_by_product)
        d["is_weekend"] = pd.NA
        d["is_unchanged"] = pd.NA
        d["spec"] = pd.NA
        d["ingest_priority"] = 0  # daily wins
        frames.append(d)

    if not history.empty:
        h = history.copy()
        h["date"] = pd.to_datetime(h["date"]).dt.date
        h["ppid"] = h["ppid"].astype(int)
        h["product"] = h["ppid"].map(product_by_ppid)
        # Drop history rows for ppids we do not map to a desk product key.
        h = h[h["product"].notna()].copy()
        if not h.empty:
            h["price"] = h["benchmark_price"]
            # Use None (not pd.NA) so concat keeps object dtypes stable with daily.
            h["price_net"] = None
            h["product_label"] = None
            h["sector"] = None
            h["unit"] = "RMB/mt"
            h["tax_basis"] = None
            h["source_product_id"] = h["ppid"].astype(str)
            h["source_url"] = "https://www.100ppi.com/dj/"
            h["fetched_at"] = h["scraped_at"]
            h["ingest_priority"] = 1
            frames.append(h)

    if not frames:
        return pd.DataFrame()

    combined = pd.concat(frames, ignore_index=True, sort=False)
    combined = combined.sort_values(
        ["product", "date", "ingest_priority"]
    ).drop_duplicates(subset=["product", "date"], keep="first")
    combined = combined.drop(columns=["ingest_priority", "benchmark_price", "scraped_at"], errors="ignore")
    return combined.sort_values(["product", "date"]).reset_index(drop=True)
