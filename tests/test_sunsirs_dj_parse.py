"""Unit tests for 100ppi /dj/ parser (no network)."""

from __future__ import annotations

from pathlib import Path

import pandas as pd

from oil_data_ingest.sunsirs.catalog import build_product_dim, product_ppid_map
from oil_data_ingest.sunsirs.dj_parse import parse_dj_table
from oil_data_ingest.sunsirs.dj_store import upsert_history
from oil_data_ingest.sunsirs.pipeline import load_config

_FIXTURE = (
    Path(__file__).resolve().parent
    / "fixtures"
    / "sunsirs"
    / "dj_settlement_table.html"
)


def test_parse_dj_fixture_has_dated_rows():
    html = _FIXTURE.read_text(encoding="utf-8", errors="replace")
    df = parse_dj_table(html)
    assert not df.empty
    assert list(df.columns) == ["date", "benchmark_price", "spec"]
    assert len(df) == 60
    assert df["date"].min() == pd.Timestamp("2026-10-04")
    assert df["date"].max() == pd.Timestamp("2026-12-02")
    assert float(df.loc[df["date"] == "2026-12-02", "benchmark_price"].iloc[0]) == 8162.50
    # Spec subtitle preserved on every row
    assert "Hydrogenation" in str(df["spec"].iloc[0])


def test_upsert_history_idempotent_on_ppid_date():
    html = _FIXTURE.read_text(encoding="utf-8", errors="replace")
    base = parse_dj_table(html).copy()
    base.insert(1, "ppid", 882)
    base["is_weekend"] = base["date"].dt.dayofweek >= 5
    base["is_unchanged"] = base["benchmark_price"].diff().eq(0)
    base["source"] = "100ppi_dj"
    base["scraped_at"] = pd.Timestamp("2026-12-03T00:00:00Z")

    combined, stats = upsert_history(pd.DataFrame(), base)
    assert stats["added"] == 60
    again, stats2 = upsert_history(combined, base)
    assert stats2["added"] == 0
    assert len(again) == 60


def test_product_ppid_map_matches_source_id():
    cfg = load_config()
    mapping = product_ppid_map(cfg)
    assert mapping["gasoline"] == 437
    assert mapping["naphtha"] == 882
    assert mapping["ethylene"] == 985  # same-id trial; not in catalog CSV


def test_product_dim_includes_mapped_ethylene_even_if_absent_from_catalog():
    cfg = load_config()
    dim = build_product_dim(cfg)
    eth = dim.loc[dim["ppid"] == 985]
    assert len(eth) == 1
    assert eth.iloc[0]["product_key"] == "ethylene"
    assert bool(eth.iloc[0]["in_catalog"]) is False
