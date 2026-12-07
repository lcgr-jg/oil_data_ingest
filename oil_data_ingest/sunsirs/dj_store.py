"""Parquet landing for 100ppi /dj/ benchmark history."""

from __future__ import annotations

from pathlib import Path

import pandas as pd

from oil_data_ingest.sunsirs.dj_parse import HISTORY_COLUMNS

_KEY = ["ppid", "date"]


def load_history(path: Path) -> pd.DataFrame:
    if not path.exists():
        return pd.DataFrame(columns=HISTORY_COLUMNS)
    df = pd.read_parquet(path)
    for col in HISTORY_COLUMNS:
        if col not in df.columns:
            df[col] = pd.NA
    return df[HISTORY_COLUMNS]


def upsert_history(
    existing: pd.DataFrame,
    new: pd.DataFrame,
) -> tuple[pd.DataFrame, dict]:
    """
    Merge backfill rows on (ppid, date).

    Newer scrapes win on the natural key so a re-run refreshes overlapping
    windows without duplicating dates. This store is history-only; daily UK
    prices live in prices.parquet and take precedence in the unified reader.
    """
    if new.empty:
        return existing.copy(), {"added": 0, "updated": 0, "unchanged": 0}

    new = new[HISTORY_COLUMNS].copy()
    if existing.empty:
        combined = new.sort_values(["ppid", "date"]).reset_index(drop=True)
        return combined, {"added": len(new), "updated": 0, "unchanged": 0}

    existing = existing[HISTORY_COLUMNS].copy()
    for frame in (existing, new):
        frame["date"] = pd.to_datetime(frame["date"]).dt.date
        frame["ppid"] = frame["ppid"].astype(int)

    before_keys = set(map(tuple, existing[_KEY].itertuples(index=False, name=None)))
    new_keys = set(map(tuple, new[_KEY].itertuples(index=False, name=None)))
    overlap = before_keys & new_keys

    combined = pd.concat([existing, new], ignore_index=True)
    combined = combined.drop_duplicates(subset=_KEY, keep="last")
    combined = combined.sort_values(["ppid", "date"]).reset_index(drop=True)

    after_keys = set(map(tuple, combined[_KEY].itertuples(index=False, name=None)))
    added = len(after_keys - before_keys)
    updated = len(overlap)
    unchanged = max(0, len(new_keys) - added - updated)
    return combined, {"added": added, "updated": updated, "unchanged": unchanged}


def save_history(df: pd.DataFrame, path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    out = df[HISTORY_COLUMNS].copy()
    out["date"] = pd.to_datetime(out["date"])
    out["ppid"] = out["ppid"].astype(int)
    out.to_parquet(path, index=False)
    return path
