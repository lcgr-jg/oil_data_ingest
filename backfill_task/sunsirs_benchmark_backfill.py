"""
Backfill SunSirs / 生意社 benchmark prices (基准价) from https://www.100ppi.com/dj/

NOTE: Canonical integration now lives under oil_data_ingest.sunsirs (dj_*) and
      scripts/backfill_sunsirs_dj.py. Prefer that path — it upserts into
      data/processed/sunsirs/benchmark_history.parquet and never touches the
      daily prices.parquet. This file is kept as the original standalone prototype.

How the page works (from the saved HTML):
  - A plain HTML form POSTs back to /dj/ with:
        category, ppid, pubDate (YYYY-MM-DD), days (<= 60), factor, fob, btn_refer
  - pubDate is the END of the window; the table covers `days` calendar days back
    to and including that date (e.g. pubDate=2026-12-02, days=60 -> 2026-10-04..2026-12-02).
  - Response has a <table class="mb-3"> with columns:
        time | Benchmark price | Adjustment coefficient | Premium | Settlement price
    plus a final "mean" row (dropped here).
  - With factor=1 and fob=0, settlement price == benchmark price.
  - Weekends/holidays are included with the prior value carried forward.

So a backfill is just: walk backwards in 60-day windows and stack the tables.

Usage (standalone prototype):
    python sunsirs_benchmark_backfill.py --ppid 882 --start 2018-01-01 --out naphtha.parquet
    python sunsirs_benchmark_backfill.py --ppid 882 437 490 --start 2020-01-01 --out energy.parquet

Preferred (repo integration):
    python ../scripts/backfill_sunsirs_dj.py --ppid 882 --start 2026-09-01 -v
"""

from __future__ import annotations

import argparse
import logging
import re
import time
from datetime import date, datetime, timedelta

import pandas as pd
import requests
from bs4 import BeautifulSoup

URL = "https://www.100ppi.com/dj/"
MAX_DAYS = 60
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"
    ),
    "Referer": URL,
    "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
}

log = logging.getLogger("sunsirs_backfill")


# --------------------------------------------------------------------------- parsing
def parse_table(html: str) -> pd.DataFrame:
    """Parse the settlement table from a /dj/ response. Returns empty df if none."""
    soup = BeautifulSoup(html, "html.parser")

    # Product type subtitle, e.g. "(类型：加氢；2026/10/04 - 2026/12/02)" -- useful metadata
    h2 = soup.select_one("div.djtabdiv h2")
    spec = h2.get_text(strip=True) if h2 else None

    table = soup.find("table", class_="mb-3")
    if table is None:
        return pd.DataFrame()

    records = []
    for tr in table.find_all("tr"):
        cells = [td.get_text(strip=True) for td in tr.find_all(["td", "th"])]
        if len(cells) < 2 or not DATE_RE.match(cells[0]):
            continue  # header row and the trailing "mean" row
        records.append(
            {
                "date": cells[0],
                "benchmark_price": pd.to_numeric(cells[1], errors="coerce"),
            }
        )

    df = pd.DataFrame(records)
    if not df.empty:
        df["date"] = pd.to_datetime(df["date"])
        df["spec"] = spec
    return df


# --------------------------------------------------------------------------- fetching
def fetch_window(
    session: requests.Session, ppid: int, end: date, days: int = MAX_DAYS,
    retries: int = 3, backoff: float = 5.0,
) -> pd.DataFrame:
    payload = {
        "category": "",          # only drives the dropdown in the browser
        "ppid": str(ppid),
        "pubDate": end.isoformat(),
        "days": str(days),
        "factor": "1",
        "fob": "0",
        "btn_refer": "计算结算价",
    }
    for attempt in range(1, retries + 1):
        try:
            r = session.post(URL, data=payload, headers=HEADERS, timeout=30)
            r.raise_for_status()
            r.encoding = r.apparent_encoding or "utf-8"
            return parse_table(r.text)
        except requests.RequestException as e:
            log.warning("ppid=%s end=%s attempt %d failed: %s", ppid, end, attempt, e)
            time.sleep(backoff * attempt)
    raise RuntimeError(f"Failed ppid={ppid} end={end} after {retries} attempts")


def backfill(
    ppid: int, start: date, end: date | None = None,
    pause: float = 2.0, stop_after_empty: int = 2,
) -> pd.DataFrame:
    """Walk backwards from `end` to `start` in 60-day windows."""
    end = end or (date.today() - timedelta(days=1))  # form wants a date before today
    session = requests.Session()
    session.get(URL, headers=HEADERS, timeout=30)  # pick up any cookies

    frames, empties, cursor = [], 0, end
    while cursor >= start:
        days = min(MAX_DAYS, (cursor - start).days + 1)
        df = fetch_window(session, ppid, cursor, days)
        log.info("ppid=%s %s..%s -> %d rows", ppid,
                 cursor - timedelta(days=days - 1), cursor, len(df))
        if df.empty:
            empties += 1
            if empties >= stop_after_empty:  # ran past the start of history
                log.info("ppid=%s: no data before ~%s, stopping", ppid, cursor)
                break
        else:
            empties = 0
            frames.append(df)
        cursor -= timedelta(days=days)
        time.sleep(pause)  # be polite

    if not frames:
        return pd.DataFrame(columns=["date", "ppid", "benchmark_price", "spec"])

    out = (
        pd.concat(frames)
        .drop_duplicates("date")
        .sort_values("date")
        .reset_index(drop=True)
    )
    out = out[out["date"].dt.date >= start]
    out.insert(1, "ppid", ppid)
    # Flag rows that are just the previous value rolled over a weekend/holiday
    out["is_weekend"] = out["date"].dt.dayofweek >= 5
    out["is_unchanged"] = out["benchmark_price"].diff().eq(0)
    out["source"] = "100ppi_dj"
    out["scraped_at"] = datetime.utcnow()
    return out


# --------------------------------------------------------------------------- CLI
def main() -> None:
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--ppid", type=int, nargs="+", required=True,
                   help="product ids, e.g. 882 naphtha, 437 gasoline, 490 diesel")
    p.add_argument("--start", type=date.fromisoformat, required=True)
    p.add_argument("--end", type=date.fromisoformat, default=None)
    p.add_argument("--pause", type=float, default=2.0, help="seconds between requests")
    p.add_argument("--out", default="sunsirs_benchmark.parquet")
    args = p.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    result = pd.concat(
        [backfill(pid, args.start, args.end, pause=args.pause) for pid in args.ppid],
        ignore_index=True,
    )
    if args.out.endswith(".csv"):
        result.to_csv(args.out, index=False, encoding="utf-8-sig")
    else:
        result.to_parquet(args.out, index=False)
    log.info("wrote %d rows to %s", len(result), args.out)


if __name__ == "__main__":
    main()
