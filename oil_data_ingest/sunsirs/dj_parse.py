"""Parse 100ppi.com /dj/ settlement HTML into tidy benchmark rows."""

from __future__ import annotations

import re

import pandas as pd
from bs4 import BeautifulSoup

DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

# Stable landing schema for the historical backfill store.
HISTORY_COLUMNS = [
    "date",
    "ppid",
    "benchmark_price",
    "spec",
    "is_weekend",
    "is_unchanged",
    "source",
    "scraped_at",
]


def parse_dj_table(html: str) -> pd.DataFrame:
    """
    Parse the settlement table from a /dj/ response.

    Returns columns date, benchmark_price, spec (empty DataFrame if no table).
    Drops the trailing "mean" / non-date rows.
    """
    soup = BeautifulSoup(html, "html.parser")

    # Product type subtitle, e.g. "(Type: Hydrogenation; 2026/10/04 - 2026/12/02)"
    h2 = soup.select_one("div.djtabdiv h2")
    spec = h2.get_text(strip=True) if h2 else None

    table = soup.find("table", class_="mb-3")
    if table is None:
        return pd.DataFrame(columns=["date", "benchmark_price", "spec"])

    records: list[dict] = []
    for tr in table.find_all("tr"):
        cells = [td.get_text(strip=True) for td in tr.find_all(["td", "th"])]
        if len(cells) < 2 or not DATE_RE.match(cells[0]):
            continue
        records.append(
            {
                "date": cells[0],
                "benchmark_price": pd.to_numeric(cells[1], errors="coerce"),
            }
        )

    df = pd.DataFrame(records)
    if df.empty:
        return pd.DataFrame(columns=["date", "benchmark_price", "spec"])

    df["date"] = pd.to_datetime(df["date"])
    df["spec"] = spec
    return df
