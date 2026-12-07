"""
Backfill SunSirs / 100ppi benchmark history (https://www.100ppi.com/dj/).

Usage
-----
  # Small live test (one ppid, ~3 months) — run this first and inspect output:
  python scripts/backfill_sunsirs_dj.py --ppid 882 --start 2026-09-01 -v

  # Config default start (2015-12-31) for enabled products:
  python scripts/backfill_sunsirs_dj.py -v

  # Single product key from sunsirs.yaml:
  python scripts/backfill_sunsirs_dj.py --product naphtha --start 2015-12-31 -v
"""

from __future__ import annotations

import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from oil_data_ingest.cli import main_sunsirs_dj_backfill  # noqa: E402

if __name__ == "__main__":
    main_sunsirs_dj_backfill()
