"""Config-driven SunSirs fetch → multi-product prices.parquet."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pandas as pd
import yaml

from oil_data_ingest.paths import CONFIG_DIR, resolve_under_repo
from oil_data_ingest.sunsirs.client import SunsirsClient
from oil_data_ingest.sunsirs.normalize import attach_net_prices
from oil_data_ingest.sunsirs.parse import parse_product_page
from oil_data_ingest.sunsirs.store import load_prices, save_prices, upsert_prices


def load_config(path: Path | None = None) -> dict[str, Any]:
    cfg_path = path or (CONFIG_DIR / "sunsirs.yaml")
    with cfg_path.open(encoding="utf-8") as f:
        return yaml.safe_load(f)


def sunsirs_source(meta: dict[str, Any]) -> dict[str, Any] | None:
    """
    Resolve the active SunSirs endpoint for a product.

    Prefers meta['sources'] entries with source==sunsirs; falls back to legacy
    top-level id/url keys so older YAML still works.
    """
    for entry in meta.get("sources") or []:
        if str(entry.get("source", "")).lower() == "sunsirs":
            return entry
    if "id" in meta or "source_id" in meta or "url" in meta:
        return {
            "source": "sunsirs",
            "source_id": meta.get("source_id", meta.get("id")),
            "url": meta.get("url"),
        }
    return None


def select_products(
    config: dict[str, Any],
    *,
    products: list[str] | None = None,
    all_configured: bool = False,
) -> dict[str, dict[str, Any]]:
    """
    Resolve which product keys to fetch.

    Default: enabled=true in YAML. --product overrides. --all ignores enabled.
    """
    registry: dict[str, dict[str, Any]] = config.get("products") or {}
    if products:
        missing = [p for p in products if p not in registry]
        if missing:
            known = ", ".join(sorted(registry))
            raise KeyError(f"Unknown product(s) {missing}; known: {known}")
        return {p: registry[p] for p in products}
    if all_configured:
        return dict(registry)
    return {k: v for k, v in registry.items() if v.get("enabled", False)}


def run_sunsirs_fetch(
    *,
    config_path: Path | None = None,
    products: list[str] | None = None,
    all_configured: bool = False,
    save_raw: bool = False,
) -> dict[str, Any]:
    """
    Fetch selected SunSirs product pages and upsert into one prices table.

    Continues past per-product failures and returns them in ``failures`` so
    missing IDs/endpoints are listed rather than guessed. On-page history
    (~6 prints) is backfilled on every successful parse.

    Returns a summary dict for the CLI.
    """
    config = load_config(config_path)
    unit_default = "RMB/mt"
    landing = config.get("landing") or {}
    prices_path = resolve_under_repo(
        landing.get("prices", "data/processed/sunsirs/prices.parquet")
    )
    raw_dir = resolve_under_repo(landing.get("raw_dir", "data/raw/sunsirs"))

    selected = select_products(
        config, products=products, all_configured=all_configured
    )
    if not selected:
        raise SystemExit(
            "No products selected — enable entries in config/sunsirs.yaml "
            "or pass --product / --all"
        )

    client = SunsirsClient()
    fetched_at = datetime.now(timezone.utc)
    frames: list[pd.DataFrame] = []
    per_product: dict[str, int] = {}
    failures: list[dict[str, str]] = []
    warnings: list[str] = []

    for key, meta in selected.items():
        src = sunsirs_source(meta)
        if src is None or not src.get("url") or src.get("source_id") is None:
            failures.append(
                {
                    "product": key,
                    "source_id": str((src or {}).get("source_id", "")),
                    "url": str((src or {}).get("url", "")),
                    "error": "no sunsirs source_id/url in config",
                }
            )
            continue

        url = str(src["url"])
        source_id = src["source_id"]
        unit = meta.get("unit", unit_default)
        tax_basis = str(meta.get("tax_basis", "vat"))
        provider = str(src.get("source", "sunsirs"))

        try:
            html = client.get_html(url)
            if save_raw:
                stamp = fetched_at.strftime("%Y%m%dT%H%M%SZ")
                out_raw = raw_dir / key / f"{stamp}.html"
                out_raw.parent.mkdir(parents=True, exist_ok=True)
                out_raw.write_text(html, encoding="utf-8")

            frame = parse_product_page(
                html,
                product=key,
                source_product_id=source_id,
                source_url=url,
                unit=unit,
                tax_basis=tax_basis,
                source=provider,
                fetched_at=fetched_at,
            )
            frame = attach_net_prices(frame, config)
            # Flag severely stale on-page history (e.g. ethylene stuck in 2022).
            latest = pd.to_datetime(frame["date"]).max()
            age_days = (pd.Timestamp.today().normalize() - latest.normalize()).days
            if age_days >= 30:
                warnings.append(
                    f"{key} id={source_id}: on-page history ends {latest.date()} "
                    f"({age_days}d old) — backfilled as published, treat as stale"
                )
            per_product[key] = len(frame)
            frames.append(frame)
        except Exception as exc:
            failures.append(
                {
                    "product": key,
                    "source_id": str(source_id),
                    "url": url,
                    "error": f"{type(exc).__name__}: {exc}",
                }
            )

    new = pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()
    if not new.empty:
        new = attach_net_prices(new, config)
    existing = load_prices(prices_path)
    # Backfill tax_basis / price_net on legacy rows when possible.
    if not existing.empty:
        existing = attach_net_prices(existing, config)
    combined, stats = upsert_prices(existing, new)
    if not combined.empty:
        combined = attach_net_prices(combined, config)
    save_prices(combined, prices_path)

    return {
        "prices_path": str(prices_path),
        "products": per_product,
        "rows_total": len(combined),
        "upsert": stats,
        "failures": failures,
        "warnings": warnings,
    }
