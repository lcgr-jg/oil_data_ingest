"""Interactive Plotly explorer for 100ppi /dj/ benchmark history."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pandas as pd

from oil_data_ingest.paths import resolve_under_repo
from oil_data_ingest.sunsirs.catalog import product_ppid_map
from oil_data_ingest.sunsirs.dj_store import load_history
from oil_data_ingest.sunsirs.pipeline import load_config


def _label_for_ppid(ppid: int, product_by_ppid: dict[int, str]) -> str:
    key = product_by_ppid.get(ppid)
    return f"{key} ({ppid})" if key else f"ppid {ppid}"


def load_history_for_plot(
    *,
    config: dict[str, Any] | None = None,
    history_path: Path | None = None,
) -> pd.DataFrame:
    """Load history and attach desk product_key labels when mapped."""
    cfg = config or load_config()
    landing = cfg.get("landing") or {}
    history_path = history_path or resolve_under_repo(
        landing.get("history", "data/processed/sunsirs/benchmark_history.parquet")
    )
    hist = load_history(history_path)
    if hist.empty:
        return hist

    out = hist.copy()
    out["date"] = pd.to_datetime(out["date"])
    out["ppid"] = out["ppid"].astype(int)
    product_by_ppid = {v: k for k, v in product_ppid_map(cfg).items()}
    out["product"] = out["ppid"].map(product_by_ppid)
    out["series"] = out["ppid"].map(lambda p: _label_for_ppid(int(p), product_by_ppid))
    return out.sort_values(["series", "date"]).reset_index(drop=True)


def plot_benchmark_history(
    history: pd.DataFrame | None = None,
    *,
    out_path: Path,
    config: dict[str, Any] | None = None,
    history_path: Path | None = None,
    title: str = "SunSirs / 100ppi benchmark history",
) -> Path:
    """
    Write an interactive HTML with a product dropdown over the full scraped history.

    Soft-depends on plotly (shared Coding venv / desk_reports).
    """
    try:
        import plotly.graph_objects as go
    except ImportError as exc:
        raise ImportError(
            "plotly is required for history plots. "
            "Install into the Coding venv: pip install plotly"
        ) from exc

    df = history if history is not None else load_history_for_plot(
        config=config, history_path=history_path
    )
    if df is None or df.empty:
        raise ValueError(
            "No history rows to plot — run scripts/backfill_sunsirs_dj.py first."
        )

    series_list = sorted(df["series"].astype(str).unique())
    fig = go.Figure()

    for i, series in enumerate(series_list):
        grp = df.loc[df["series"].astype(str) == series].sort_values("date")
        weekdays = grp.loc[~grp["is_weekend"].fillna(False).astype(bool)]
        weekends = grp.loc[grp["is_weekend"].fillna(False).astype(bool)]
        show_leg = i == 0
        visible = i == 0

        fig.add_trace(
            go.Scatter(
                x=weekdays["date"],
                y=weekdays["benchmark_price"],
                mode="lines",
                name="weekday",
                legendgroup="weekday",
                line=dict(color="#1f77b4", width=1.5),
                visible=visible,
                showlegend=show_leg,
                hovertemplate="%{x|%Y-%m-%d}<br>%{y:.2f} RMB/mt<extra>weekday</extra>",
            )
        )
        fig.add_trace(
            go.Scatter(
                x=weekends["date"],
                y=weekends["benchmark_price"],
                mode="markers",
                name="weekend carry",
                legendgroup="weekend",
                marker=dict(color="#adb5bd", size=4, opacity=0.7),
                visible=visible,
                showlegend=show_leg,
                hovertemplate=(
                    "%{x|%Y-%m-%d}<br>%{y:.2f} RMB/mt<extra>weekend</extra>"
                ),
            )
        )

    traces_per_series = 2
    buttons = []
    for i, series in enumerate(series_list):
        vis = [False] * (traces_per_series * len(series_list))
        start = i * traces_per_series
        vis[start] = True
        vis[start + 1] = True
        sub = df.loc[df["series"].astype(str) == series]
        d0 = pd.to_datetime(sub["date"]).min().date()
        d1 = pd.to_datetime(sub["date"]).max().date()
        buttons.append(
            dict(
                label=series,
                method="update",
                args=[
                    {"visible": vis},
                    {
                        "title": (
                            f"{title} — {series} "
                            f"({len(sub):,} rows, {d0} → {d1})"
                        )
                    },
                ],
            )
        )

    first = series_list[0]
    first_sub = df.loc[df["series"].astype(str) == first]
    fig.update_layout(
        title=(
            f"{title} — {first} "
            f"({len(first_sub):,} rows, "
            f"{pd.to_datetime(first_sub['date']).min().date()} → "
            f"{pd.to_datetime(first_sub['date']).max().date()})"
        ),
        template="plotly_white",
        height=640,
        legend=dict(orientation="h", yanchor="bottom", y=1.02, x=0),
        yaxis_title="RMB/mt",
        xaxis_title="date",
        updatemenus=[
            dict(
                type="dropdown",
                x=1.0,
                xanchor="right",
                y=1.14,
                buttons=buttons,
            )
        ],
        margin=dict(t=100),
    )

    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    fig.write_html(str(out_path), include_plotlyjs="cdn", full_html=True)
    return out_path
