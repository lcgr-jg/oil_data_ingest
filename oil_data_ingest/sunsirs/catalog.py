"""SunSirs product dimension: catalog CSV + daily product_key mapping."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pandas as pd

from oil_data_ingest.paths import resolve_under_repo
from oil_data_ingest.sunsirs.pipeline import load_config, sunsirs_source

DIM_COLUMNS = [
    "ppid",
    "category_id",
    "category",
    "name_cn",
    "name_en",
    "product_key",
    "source_id",
    "daily_enabled",
    "in_catalog",
]


def resolve_ppid(src: dict[str, Any] | None) -> int | None:
    """Prefer explicit ppid; fall back to UK source_id (same-id assumption)."""
    if not src:
        return None
    raw = src.get("ppid", src.get("source_id"))
    if raw is None:
        return None
    return int(raw)


def product_ppid_map(config: dict[str, Any] | None = None) -> dict[str, int]:
    """Map config product_key → ppid for every product that has a sunsirs source."""
    cfg = config or load_config()
    out: dict[str, int] = {}
    for key, meta in (cfg.get("products") or {}).items():
        src = sunsirs_source(meta)
        ppid = resolve_ppid(src)
        if ppid is not None:
            out[key] = ppid
    return out


def load_catalog_csv(path: Path | None = None, config: dict[str, Any] | None = None) -> pd.DataFrame:
    cfg = config or load_config()
    landing = cfg.get("landing") or {}
    csv_path = path or resolve_under_repo(
        landing.get("catalog_csv", "data/reference/sunsirs_ppid_catalog.csv")
    )
    df = pd.read_csv(csv_path)
    expected = {"category_id", "category", "ppid", "name_cn", "name_en"}
    missing = expected - set(df.columns)
    if missing:
        raise ValueError(f"Catalog CSV missing columns: {sorted(missing)}")
    df = df.copy()
    df["ppid"] = df["ppid"].astype(int)
    return df


def build_product_dim(
    config: dict[str, Any] | None = None,
    catalog_path: Path | None = None,
) -> pd.DataFrame:
    """
    Idempotent dimension frame: full catalog plus any mapped ppids not in CSV.

    product_key / source_id / daily_enabled come from sunsirs.yaml when mapped.
    """
    cfg = config or load_config()
    catalog = load_catalog_csv(catalog_path, cfg)
    catalog = catalog.assign(in_catalog=True)

    registry = cfg.get("products") or {}
    mapped_rows: list[dict[str, Any]] = []
    for key, meta in registry.items():
        src = sunsirs_source(meta)
        ppid = resolve_ppid(src)
        if ppid is None:
            continue
        mapped_rows.append(
            {
                "ppid": ppid,
                "product_key": key,
                "source_id": int(src["source_id"]) if src and src.get("source_id") is not None else pd.NA,
                "daily_enabled": bool(meta.get("enabled", False)),
            }
        )
    mapped = pd.DataFrame(mapped_rows)

    dim = catalog.merge(mapped, on="ppid", how="outer")
    dim["in_catalog"] = dim["in_catalog"].eq(True)
    dim["daily_enabled"] = dim["daily_enabled"].eq(True)
    for col in ("category_id", "category", "name_cn", "name_en", "product_key"):
        if col not in dim.columns:
            dim[col] = pd.NA
    # source_id for unmapped catalog rows stays NA
    if "source_id" not in dim.columns:
        dim["source_id"] = pd.NA

    dim = dim[DIM_COLUMNS].sort_values(["category", "ppid"], na_position="last")
    return dim.reset_index(drop=True)


def save_product_dim(df: pd.DataFrame, path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    out = df[DIM_COLUMNS].copy()
    out["ppid"] = out["ppid"].astype(int)
    out.to_parquet(path, index=False)
    return path


def load_or_build_product_dim(
    *,
    config_path: Path | None = None,
    catalog_path: Path | None = None,
    write: bool = True,
) -> tuple[pd.DataFrame, Path]:
    """Build dim from CSV + YAML and optionally write the parquet landing."""
    cfg = load_config(config_path)
    landing = cfg.get("landing") or {}
    dim_path = resolve_under_repo(
        landing.get("product_dim", "data/processed/sunsirs/product_dim.parquet")
    )
    dim = build_product_dim(cfg, catalog_path)
    if write:
        save_product_dim(dim, dim_path)
    return dim, dim_path
