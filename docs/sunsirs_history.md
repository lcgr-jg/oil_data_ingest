# SunSirs / 100ppi history — command reference

Daily UK scrape stays the source of truth going forward (`prices.parquet`).  
Historical backfill from `https://www.100ppi.com/dj/` lands in a **separate** store and never overwrites daily rows.

Run from `oil_data_ingest` with the shared Coding venv:

```powershell
cd "...\Coding\oil_data_ingest"
& "..\.venv\Scripts\python.exe" ...
# or, if already activated:
python ...
```

## Daily scrape (unchanged)

```powershell
python scripts/fetch_sunsirs.py
python scripts/fetch_sunsirs.py --product naphtha
python scripts/fetch_sunsirs.py --all
```

Landing: `data/processed/sunsirs/prices.parquet`

## Product dimension (catalog + YAML mapping)

```powershell
python scripts/build_sunsirs_product_dim.py
```

- Catalog CSV: `data/reference/sunsirs_ppid_catalog.csv`
- Output: `data/processed/sunsirs/product_dim.parquet`
- `ppid` in `config/sunsirs.yaml` matches UK `source_id` (ethylene `985` has no `/dj/` series)

## Historical backfill (`/dj/`)

Defaults from `config/sunsirs.yaml` → `backfill.default_start` (`2015-12-31`), 2s pause, stop after 2 empty windows.

```powershell
# Small test (one ppid, ~3 months) — do this before a long run
python scripts/backfill_sunsirs_dj.py --ppid 882 --start 2026-09-01 -v

# One product key from config
python scripts/backfill_sunsirs_dj.py --product naphtha -v

# All enabled products, full default history
python scripts/backfill_sunsirs_dj.py -v

# Explicit window / dry run
python scripts/backfill_sunsirs_dj.py --ppid 437 490 --start 2020-01-01 --end 2026-12-01 -v
python scripts/backfill_sunsirs_dj.py --product gasoline --dry-run -v
```

Landing: `data/processed/sunsirs/benchmark_history.parquet`  
Upsert key: `(ppid, date)`

## Validate daily vs history (overlap)

```powershell
python scripts/validate_sunsirs_overlap.py
python scripts/validate_sunsirs_overlap.py --plot
python scripts/validate_sunsirs_overlap.py --plot --plot-out data/processed/sunsirs/overlap_validation.html
```

Expect mismatches = 0 when mapping/parsing are correct.

## Plot full scraped history

```powershell
python scripts/plot_sunsirs_history.py
python scripts/plot_sunsirs_history.py --out data/processed/sunsirs/benchmark_history.html
```

Product dropdown; weekday line + weekend carry markers.

## Key paths

| Path | Role |
|------|------|
| `config/sunsirs.yaml` | products, `ppid`, landing + backfill defaults |
| `data/reference/sunsirs_ppid_catalog.csv` | 444-product reference catalog |
| `data/processed/sunsirs/prices.parquet` | daily UK scrape |
| `data/processed/sunsirs/benchmark_history.parquet` | `/dj/` history |
| `data/processed/sunsirs/product_dim.parquet` | catalog + product_key map |
| `data/processed/sunsirs/benchmark_history.html` | history explorer |
| `data/processed/sunsirs/overlap_validation.html` | overlap chart |

## China fuels desk report

`desk_reports/china_fuels/report.py` loads **unified** daily + history (daily wins),
drops weekend carry-forwards, attaches `price_net`, and charts the last **730 days**
(override with `--chart-lookback-days`).

```powershell
cd "...\Coding\desk_reports\china_fuels"
python report.py --save-only
python report.py --save-only --chart-lookback-days 1825   # ~5y if you want longer
```

## Notes

- Unified reader (prefer daily): `oil_data_ingest.sunsirs.unify.load_unified_prices`
- Ethylene (`ppid` 985): UK page only; `/dj/` returns empty — skip or find another id later
- Prefetch / Prefect gap-fill: not wired yet (optional phase 2)
