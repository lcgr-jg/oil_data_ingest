"""SunSirs China spot price ingest (multi-product landing table)."""

from oil_data_ingest.sunsirs.dj_pipeline import run_sunsirs_dj_backfill
from oil_data_ingest.sunsirs.pipeline import run_sunsirs_fetch

__all__ = ["run_sunsirs_fetch", "run_sunsirs_dj_backfill"]
