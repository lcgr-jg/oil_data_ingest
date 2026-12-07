"""Overlap validator plot (no network; plotly optional)."""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import pytest

from oil_data_ingest.sunsirs.validate import plot_overlap_comparison

plotly = pytest.importorskip("plotly")


def test_plot_overlap_writes_html(tmp_path: Path):
    dates = pd.to_datetime(["2026-12-01", "2026-12-02", "2026-12-03"])
    overlap = pd.DataFrame(
        {
            "date": list(dates) + list(dates),
            "product": ["naphtha"] * 3 + ["gasoline"] * 3,
            "ppid": [882] * 3 + [437] * 3,
            "daily_price": [8000.0, 8100.0, 8200.0, 8500.0, 8600.0, 8700.5],
            "history_price": [8000.0, 8100.0, 8210.0, 8500.0, 8600.0, 8700.0],
            "signed_diff": [0.0, 0.0, -10.0, 0.0, 0.0, 0.5],
            "abs_diff": [0.0, 0.0, 10.0, 0.0, 0.0, 0.5],
            "match": [True, True, False, True, True, False],
        }
    )
    result = {
        "overlap": overlap,
        "atol": 0.01,
        "by_product": {
            "naphtha": {"overlap": 3, "mismatches": 1},
            "gasoline": {"overlap": 3, "mismatches": 1},
        },
    }
    out = tmp_path / "overlap.html"
    path = plot_overlap_comparison(result, out_path=out)
    assert path.exists()
    html = path.read_text(encoding="utf-8")
    assert "plotly" in html.lower()
    assert "naphtha" in html
