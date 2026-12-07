"""HTTP client for 100ppi.com /dj/ benchmark settlement windows."""

from __future__ import annotations

import logging
import time
from datetime import date
from typing import Final

import pandas as pd
import requests

from oil_data_ingest.sunsirs.dj_parse import parse_dj_table

URL: Final = "https://www.100ppi.com/dj/"
MAX_DAYS: Final = 60

HEADERS: Final = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"
    ),
    "Referer": URL,
    "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
}

log = logging.getLogger("sunsirs.dj")


class DjClient:
    """Sequential POSTs to /dj/; no parallel requests."""

    def __init__(
        self,
        *,
        timeout: float = 30.0,
        retries: int = 3,
        backoff: float = 5.0,
    ) -> None:
        self.timeout = timeout
        self.retries = retries
        self.backoff = backoff
        self.session = requests.Session()
        # Warm cookies once (form pages sometimes set session state).
        self.session.get(URL, headers=HEADERS, timeout=self.timeout)

    def fetch_window(
        self,
        ppid: int,
        end: date,
        days: int = MAX_DAYS,
    ) -> pd.DataFrame:
        payload = {
            "category": "",
            "ppid": str(ppid),
            "pubDate": end.isoformat(),
            "days": str(days),
            "factor": "1",
            "fob": "0",
            "btn_refer": "计算结算价",
        }
        for attempt in range(1, self.retries + 1):
            try:
                resp = self.session.post(
                    URL, data=payload, headers=HEADERS, timeout=self.timeout
                )
                resp.raise_for_status()
                resp.encoding = resp.apparent_encoding or "utf-8"
                return parse_dj_table(resp.text)
            except requests.RequestException as exc:
                log.warning(
                    "ppid=%s end=%s attempt %d failed: %s",
                    ppid,
                    end,
                    attempt,
                    exc,
                )
                time.sleep(self.backoff * attempt)
        raise RuntimeError(f"Failed ppid={ppid} end={end} after {self.retries} attempts")
