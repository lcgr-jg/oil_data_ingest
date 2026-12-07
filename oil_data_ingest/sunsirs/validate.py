"""Compare daily UK scrape vs 100ppi backfill on overlapping dates."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pandas as pd

from oil_data_ingest.paths import resolve_under_repo
from oil_data_ingest.sunsirs.catalog import product_ppid_map
from oil_data_ingest.sunsirs.dj_store import load_history
from oil_data_ingest.sunsirs.pipeline import load_config
from oil_data_ingest.sunsirs.store import load_prices

_EMPTY_OVERLAP = pd.DataFrame(
    columns=[
        "date",
        "product",
        "ppid",
        "daily_price",
        "history_price",
        "abs_diff",
        "signed_diff",
        "match",
        "is_weekend",
        "is_unchanged",
        "spec",
    ]
)


def compare_daily_vs_history(
    *,
    config: dict[str, Any] | None = None,
    prices_path: Path | None = None,
    history_path: Path | None = None,
    atol: float = 0.01,
) -> dict[str, Any]:
    """
    Inner-join daily.price to history.benchmark_price on (ppid, date).

    Differences imply a mapping or parsing problem — both should be the same
    SunSirs benchmark print for that product/day.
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

    empty = {
        "overlap_rows": 0,
        "mismatch_rows": 0,
        "matched_rows": 0,
        "by_product": {},
        "mismatches": _EMPTY_OVERLAP.copy(),
        "overlap": _EMPTY_OVERLAP.copy(),
        "atol": atol,
    }

    if daily.empty or history.empty:
        return empty

    d = daily.copy()
    d["date"] = pd.to_datetime(d["date"]).dt.normalize()
    d["ppid"] = d["product"].map(ppid_by_product)
    d = d[d["ppid"].notna()].copy()
    d["ppid"] = d["ppid"].astype(int)
    d = d.rename(columns={"price": "daily_price"})

    h = history.copy()
    h["date"] = pd.to_datetime(h["date"]).dt.normalize()
    h["ppid"] = h["ppid"].astype(int)
    h = h.rename(columns={"benchmark_price": "history_price"})

    merged = d.merge(
        h[["ppid", "date", "history_price", "is_weekend", "is_unchanged", "spec"]],
        on=["ppid", "date"],
        how="inner",
    )
    if merged.empty:
        return empty

    merged["signed_diff"] = merged["daily_price"] - merged["history_price"]
    merged["abs_diff"] = merged["signed_diff"].abs()
    merged["match"] = merged["abs_diff"] <= atol
    mismatches = merged.loc[~merged["match"]].copy()

    by_product: dict[str, dict[str, int]] = {}
    for product, grp in merged.groupby("product"):
        by_product[str(product)] = {
            "overlap": int(len(grp)),
            "mismatches": int((~grp["match"]).sum()),
        }

    overlap = merged.sort_values(["product", "date"]).reset_index(drop=True)
    return {
        "overlap_rows": int(len(merged)),
        "mismatch_rows": int(len(mismatches)),
        "matched_rows": int(merged["match"].sum()),
        "by_product": by_product,
        "mismatches": mismatches.sort_values(["product", "date"]).reset_index(drop=True),
        "overlap": overlap,
        "atol": atol,
    }


def plot_overlap_comparison(
    result: dict[str, Any],
    *,
    out_path: Path,
    title: str = "SunSirs daily vs 100ppi history overlap",
) -> Path:
    """
    Write an interactive Plotly HTML: levels + residual by product.

    Soft-depends on plotly (shared Coding venv / desk_reports). Raises ImportError
    with an install hint if missing.
    """
    try:
        import plotly.graph_objects as go
        from plotly.subplots import make_subplots
    except ImportError as exc:
        raise ImportError(
            "plotly is required for --plot. "
            "Install into the Coding venv (already used by desk_reports): "
            "pip install plotly"
        ) from exc

    overlap: pd.DataFrame = result.get("overlap")
    if overlap is None or overlap.empty:
        raise ValueError("No overlap rows to plot — run a backfill that covers daily dates first.")

    atol = float(result.get("atol", 0.01))
    products = sorted(overlap["product"].astype(str).unique())
    # Dropdown shows one product at a time so residual scale stays readable.
    fig = make_subplots(
        rows=2,
        cols=1,
        shared_xaxes=True,
        vertical_spacing=0.08,
        row_heights=[0.62, 0.38],
        subplot_titles=("Price (RMB/mt)", f"daily − history (atol={atol:g})"),
    )

    # Two traces per product (levels daily/history) + residual + mismatch markers
    # + atol bands. Visibility toggled by dropdown.
    for i, product in enumerate(products):
        grp = overlap.loc[overlap["product"].astype(str) == product].sort_values("date")
        visible = i == 0
        # Legend entries only once (first product); other products share legendgroups.
        show_leg = i == 0
        fig.add_trace(
            go.Scatter(
                x=grp["date"],
                y=grp["daily_price"],
                mode="lines+markers",
                name="daily (sunsirs)",
                legendgroup="daily",
                line=dict(color="#1f77b4", width=2),
                marker=dict(size=6),
                visible=visible,
                showlegend=show_leg,
                hovertemplate="%{x|%Y-%m-%d}<br>daily=%{y:.2f}<extra></extra>",
            ),
            row=1,
            col=1,
        )
        fig.add_trace(
            go.Scatter(
                x=grp["date"],
                y=grp["history_price"],
                mode="lines+markers",
                name="history (100ppi)",
                legendgroup="history",
                line=dict(color="#ff7f0e", width=2, dash="dot"),
                marker=dict(size=6),
                visible=visible,
                showlegend=show_leg,
                hovertemplate="%{x|%Y-%m-%d}<br>history=%{y:.2f}<extra></extra>",
            ),
            row=1,
            col=1,
        )
        fig.add_trace(
            go.Scatter(
                x=grp["date"],
                y=grp["signed_diff"],
                mode="lines+markers",
                name="residual",
                legendgroup="residual",
                line=dict(color="#2ca02c", width=1.5),
                marker=dict(size=5),
                visible=visible,
                showlegend=show_leg,
                hovertemplate="%{x|%Y-%m-%d}<br>diff=%{y:.4f}<extra></extra>",
            ),
            row=2,
            col=1,
        )
        bad = grp.loc[~grp["match"]]
        fig.add_trace(
            go.Scatter(
                x=bad["date"],
                y=bad["signed_diff"],
                mode="markers",
                name="mismatch",
                legendgroup="mismatch",
                marker=dict(color="#d62728", size=10, symbol="x"),
                visible=visible,
                showlegend=show_leg,
                hovertemplate=(
                    "%{x|%Y-%m-%d}<br>diff=%{y:.4f}<br>MISMATCH<extra></extra>"
                ),
            ),
            row=2,
            col=1,
        )
        # Constant atol bands (reuse product dates so they span the window).
        fig.add_trace(
            go.Scatter(
                x=list(grp["date"]) + list(grp["date"][::-1]),
                y=[atol] * len(grp) + [-atol] * len(grp),
                fill="toself",
                fillcolor="rgba(44, 160, 44, 0.12)",
                line=dict(color="rgba(0,0,0,0)"),
                name="±atol",
                legendgroup="atol",
                hoverinfo="skip",
                visible=visible,
                showlegend=show_leg,
            ),
            row=2,
            col=1,
        )

    traces_per_product = 5
    buttons = []
    for i, product in enumerate(products):
        vis = [False] * (traces_per_product * len(products))
        start = i * traces_per_product
        for j in range(traces_per_product):
            vis[start + j] = True
        n_mismatch = int(result["by_product"].get(product, {}).get("mismatches", 0))
        n_overlap = int(result["by_product"].get(product, {}).get("overlap", 0))
        buttons.append(
            dict(
                label=product,
                method="update",
                args=[
                    {"visible": vis},
                    {
                        "title": (
                            f"{title} — {product} "
                            f"(overlap={n_overlap}, mismatches={n_mismatch})"
                        )
                    },
                ],
            )
        )

    first = products[0]
    fig.update_layout(
        title=(
            f"{title} — {first} "
            f"(overlap={result['by_product'].get(first, {}).get('overlap', 0)}, "
            f"mismatches={result['by_product'].get(first, {}).get('mismatches', 0)})"
        ),
        template="plotly_white",
        height=720,
        legend=dict(orientation="h", yanchor="bottom", y=1.02, x=0),
        updatemenus=[
            dict(
                type="dropdown",
                x=1.0,
                xanchor="right",
                y=1.15,
                buttons=buttons,
            )
        ],
        margin=dict(t=100),
    )
    fig.update_yaxes(title_text="RMB/mt", row=1, col=1)
    fig.update_yaxes(title_text="diff", row=2, col=1)
    fig.update_xaxes(title_text="date", row=2, col=1)

    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    fig.write_html(str(out_path), include_plotlyjs="cdn", full_html=True)
    return out_path
