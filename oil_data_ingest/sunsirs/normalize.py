"""Strip VAT / consumption tax to refinery net-realised RMB/mt."""

from __future__ import annotations

from typing import Any

import pandas as pd


def consumption_tax_rmb_mt(product: str, config: dict[str, Any]) -> float:
    """
    Official CT in RMB/mt for products listed under config.consumption_tax.

    CT = (CNY/L) × (L/t). Returns 0.0 when the product has no CT block.
    """
    block = (config.get("consumption_tax") or {}).get(product) or {}
    if not block:
        return 0.0
    return float(block["cny_per_liter"]) * float(block["liters_per_tonne"])


def net_realised_rmb_mt(
    gross: float,
    *,
    product: str,
    tax_basis: str,
    config: dict[str, Any],
) -> float:
    """
    Convert a gross SunSirs (or other) print to net realised RMB/mt.

    - If tax_basis includes VAT (`vat` or `vat+ct`): divide by (1 + vat_rate).
    - Then, only for products with a consumption_tax config entry and a basis
      that includes CT (`vat+ct` or `ct`): subtract CT RMB/mt.
    - Petchems (tax_basis `vat`, no CT block) keep VAT strip only.
    - `ex_tax` leaves the level unchanged.
    """
    price = float(gross)
    basis = (tax_basis or "").strip().lower()
    vat_rate = float(config.get("vat_rate", 0.13))

    if basis in {"vat", "vat+ct"} or basis == "vat_ct":
        price = price / (1.0 + vat_rate)
    elif basis in {"ex_tax", "ex-tax", "net"}:
        pass
    elif basis in {"ct"}:
        pass
    else:
        # Unknown basis: still strip VAT if the string mentions it.
        if "vat" in basis:
            price = price / (1.0 + vat_rate)

    # CT strip is product-driven (gasoline / naphtha only in current config)
    # and only when the quote is stated to include CT.
    includes_ct = basis in {"vat+ct", "vat_ct", "ct"} or (
        "ct" in basis and "ex" not in basis
    )
    if includes_ct:
        price = price - consumption_tax_rmb_mt(product, config)
    return price


def attach_net_prices(df: pd.DataFrame, config: dict[str, Any]) -> pd.DataFrame:
    """
    Return a copy with price_net (RMB/mt) from price + tax_basis + product.

    Rows missing tax_basis fall back to the product registry in config.
    """
    out = df.copy()
    registry = config.get("products") or {}
    nets: list[float] = []
    bases: list[str] = []
    for row in out.itertuples(index=False):
        product = str(row.product)
        meta = registry.get(product) or {}
        basis = getattr(row, "tax_basis", None)
        if basis is None or (isinstance(basis, float) and pd.isna(basis)):
            basis = meta.get("tax_basis", "vat")
        basis = str(basis)
        bases.append(basis)
        nets.append(
            net_realised_rmb_mt(
                float(row.price),
                product=product,
                tax_basis=basis,
                config=config,
            )
        )
    out["tax_basis"] = bases
    out["price_net"] = nets
    return out
