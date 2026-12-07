"""Config-driven 100ppi /dj/ historical backfill → benchmark_history.parquet."""

from __future__ import annotations

import logging
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pandas as pd

from oil_data_ingest.paths import resolve_under_repo
from oil_data_ingest.sunsirs.catalog import (
    load_or_build_product_dim,
    product_ppid_map,
    resolve_ppid,
)
from oil_data_ingest.sunsirs.dj_client import MAX_DAYS, DjClient
from oil_data_ingest.sunsirs.dj_parse import HISTORY_COLUMNS
from oil_data_ingest.sunsirs.dj_store import load_history, save_history, upsert_history
from oil_data_ingest.sunsirs.pipeline import load_config, select_products, sunsirs_source

log = logging.getLogger("sunsirs.dj")


def _backfill_defaults(config: dict[str, Any]) -> dict[str, Any]:
    block = config.get("backfill") or {}
    return {
        "default_start": date.fromisoformat(str(block.get("default_start", "2015-12-31"))),
        "pause_s": float(block.get("pause_s", 2.0)),
        "stop_after_empty": int(block.get("stop_after_empty", 2)),
        "max_days": int(block.get("max_days", MAX_DAYS)),
    }


def resolve_ppids(
    config: dict[str, Any],
    *,
    products: list[str] | None = None,
    ppids: list[int] | None = None,
    all_configured: bool = False,
) -> list[tuple[int, str | None]]:
    """
    Resolve (ppid, product_key) pairs to backfill.

    Explicit --ppid wins. Otherwise product keys from config (enabled by
    default, or --all / --product).
    """
    if ppids:
        ppid_map = product_ppid_map(config)
        key_by_ppid = {v: k for k, v in ppid_map.items()}
        return [(int(p), key_by_ppid.get(int(p))) for p in ppids]

    selected = select_products(
        config, products=products, all_configured=all_configured
    )
    pairs: list[tuple[int, str | None]] = []
    for key, meta in selected.items():
        src = sunsirs_source(meta)
        ppid = resolve_ppid(src)
        if ppid is None:
            continue
        pairs.append((ppid, key))
    return pairs


def backfill_ppid(
    client: DjClient,
    ppid: int,
    start: date,
    end: date | None = None,
    *,
    pause: float = 2.0,
    stop_after_empty: int = 2,
    max_days: int = MAX_DAYS,
) -> pd.DataFrame:
    """Walk backwards from `end` to `start` in <=60-day windows."""
    # Form wants a settled date; default to yesterday.
    end = end or (date.today() - timedelta(days=1))
    scraped_at = datetime.now(timezone.utc)

    frames: list[pd.DataFrame] = []
    empties = 0
    cursor = end
    while cursor >= start:
        days = min(max_days, (cursor - start).days + 1)
        window_start = cursor - timedelta(days=days - 1)
        df = client.fetch_window(ppid, cursor, days)
        log.info(
            "ppid=%s %s..%s -> %d rows",
            ppid,
            window_start,
            cursor,
            len(df),
        )
        if df.empty:
            empties += 1
            if empties >= stop_after_empty:
                log.info("ppid=%s: no data before ~%s, stopping", ppid, cursor)
                break
        else:
            empties = 0
            frames.append(df)
        cursor -= timedelta(days=days)
        time.sleep(pause)

    if not frames:
        return pd.DataFrame(columns=HISTORY_COLUMNS)

    out = (
        pd.concat(frames, ignore_index=True)
        .drop_duplicates("date")
        .sort_values("date")
        .reset_index(drop=True)
    )
    out = out[out["date"].dt.date >= start].copy()
    out.insert(1, "ppid", int(ppid))
    # Keep calendar-day carry-forwards; flag weekends and flat day-over-day.
    out["is_weekend"] = out["date"].dt.dayofweek >= 5
    out["is_unchanged"] = out["benchmark_price"].diff().eq(0)
    out["source"] = "100ppi_dj"
    out["scraped_at"] = scraped_at
    return out[HISTORY_COLUMNS]


def run_sunsirs_dj_backfill(
    *,
    config_path: Path | None = None,
    products: list[str] | None = None,
    ppids: list[int] | None = None,
    all_configured: bool = False,
    start: date | None = None,
    end: date | None = None,
    pause: float | None = None,
    dry_run: bool = False,
    refresh_dim: bool = True,
) -> dict[str, Any]:
    """
    Backfill selected ppids into benchmark_history.parquet.

    Does not touch prices.parquet. Re-runs upsert on (ppid, date).
    """
    config = load_config(config_path)
    defaults = _backfill_defaults(config)
    start = start or defaults["default_start"]
    pause_s = defaults["pause_s"] if pause is None else pause
    stop_after_empty = defaults["stop_after_empty"]
    max_days = defaults["max_days"]

    landing = config.get("landing") or {}
    history_path = resolve_under_repo(
        landing.get("history", "data/processed/sunsirs/benchmark_history.parquet")
    )

    pairs = resolve_ppids(
        config,
        products=products,
        ppids=ppids,
        all_configured=all_configured,
    )
    if not pairs:
        raise SystemExit(
            "No ppids selected — pass --ppid / --product, or enable products "
            "in config/sunsirs.yaml"
        )

    dim_path: Path | None = None
    if refresh_dim:
        _, dim_path = load_or_build_product_dim(config_path=config_path)

    client = DjClient()
    frames: list[pd.DataFrame] = []
    per_ppid: dict[str, int] = {}
    failures: list[dict[str, str]] = []

    for ppid, product_key in pairs:
        label = product_key or str(ppid)
        try:
            frame = backfill_ppid(
                client,
                ppid,
                start,
                end,
                pause=pause_s,
                stop_after_empty=stop_after_empty,
                max_days=max_days,
            )
            per_ppid[label] = len(frame)
            if not frame.empty:
                frames.append(frame)
        except Exception as exc:
            failures.append(
                {
                    "product": label,
                    "ppid": str(ppid),
                    "error": f"{type(exc).__name__}: {exc}",
                }
            )

    new = pd.concat(frames, ignore_index=True) if frames else pd.DataFrame(columns=HISTORY_COLUMNS)
    existing = load_history(history_path)
    combined, stats = upsert_history(existing, new)

    if not dry_run and not combined.empty:
        save_history(combined, history_path)
    elif dry_run:
        log.info("dry_run: skipped write to %s (%d combined rows)", history_path, len(combined))

    return {
        "history_path": str(history_path),
        "product_dim_path": str(dim_path) if dim_path else None,
        "start": start.isoformat(),
        "end": (end or (date.today() - timedelta(days=1))).isoformat(),
        "ppids": per_ppid,
        "rows_total": len(combined),
        "rows_fetched": len(new),
        "upsert": stats,
        "failures": failures,
        "dry_run": dry_run,
    }
