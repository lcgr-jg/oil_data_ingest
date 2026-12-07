# oil_data_ingest

Desk ingest jobs for public / API energy series. Apps (e.g. `sci_api`) should **read** the landing tables, not own the scrape.

Sources so far:
- **SunSirs** China spot prices — multi-product parquet (fuels + naphtha/aromatics/olefins);
  config carries `tax_basis` / CT rates; landing stores gross + `price_net`
- **JLC / China BBG** via Bloomberg into one table (`group` = cracks | export_arb | guided):
  - cracks: `CHPZIRGC` / `CHPZIRDC` (USD/bbl)
  - export arb: gas `CHPZSOGA` / `CHPZIRGA`; diesel `CHPZSODA` / `CHPZIRDA` (RMB/mt)
  - guided: Shandong gas `CNNDGPSD` / diesel `CNNDDPSD` (RMB/mt)

## Setup

Use the shared `Coding\.venv` (has `blpapi` for Bloomberg jobs). From `oil_data_ingest`:

```powershell
cd ..
.\.venv\Scripts\Activate.ps1
cd oil_data_ingest
pip install -e .
```

## SunSirs

Config: `config/sunsirs.yaml` (product registry + landing paths). Enabled products include fuels + naphtha/aromatics/olefins used by `desk_reports/china_fuels`. Flip flags or pass CLI products to expand.

Each sunsirs source has `source_id` (UK page) and `ppid` (100ppi `/dj/` backfill). Today they are the same integer; `ppid` is the stable history key.

**Command cheat-sheet (backfill / validate / history plot):** [`docs/sunsirs_history.md`](docs/sunsirs_history.md)

```powershell
python scripts/fetch_sunsirs.py
python scripts/fetch_sunsirs.py --product gasoline --product diesel
python scripts/fetch_sunsirs.py --all
python scripts/fetch_sunsirs.py --raw   # optional: keep HTML under data/raw/ (debug)
```

### Daily landing (source of truth going forward)

`data/processed/sunsirs/prices.parquet`

| column | meaning |
|--------|---------|
| `date` | observation date |
| `product` | stable key (`gasoline`, `diesel`, …) |
| `product_label` | label from the page |
| `sector` | e.g. Energy |
| `price` | spot print |
| `price_net` | VAT/CT-stripped RMB/mt |
| `unit` | default `RMB/mt` (not shown on UK pages) |
| `tax_basis` | `vat+ct` / `vat` / … |
| `source` | `sunsirs` |
| `source_product_id` | UK numeric id |
| `source_url` | page scraped |
| `fetched_at` | UTC pull time |

Upsert key: `(source, product, date)` — re-runs update the same day instead of duplicating.

Raw HTML (off by default; `--raw` only): `data/raw/sunsirs/{product}/{timestamp}.html`

### Historical backfill (100ppi `/dj/`)

Separate store so backfill never overwrites a daily row. Walks 60-day windows with a 2s pause; stops after 2 consecutive empty windows.

```powershell
# Small live test first (one ppid, ~3 months), then inspect the parquet:
python scripts/backfill_sunsirs_dj.py --ppid 882 --start 2026-09-01 -v

# Full history for one / all enabled products (default start 2015-12-31):
python scripts/backfill_sunsirs_dj.py --product naphtha -v
python scripts/backfill_sunsirs_dj.py -v

# Rebuild product dimension from catalog CSV + YAML mapping:
python scripts/build_sunsirs_product_dim.py

# After overlap exists, compare daily vs history prints (+ optional chart):
python scripts/validate_sunsirs_overlap.py
python scripts/validate_sunsirs_overlap.py --plot

# Explore the full scraped history (product dropdown):
python scripts/plot_sunsirs_history.py
```

| path | role |
|------|------|
| `data/reference/sunsirs_ppid_catalog.csv` | 444-product reference catalog |
| `data/processed/sunsirs/product_dim.parquet` | catalog + `product_key` mapping |
| `data/processed/sunsirs/benchmark_history.parquet` | `/dj/` history |

History columns: `date, ppid, benchmark_price, spec, is_weekend, is_unchanged, source, scraped_at`.  
Upsert key: `(ppid, date)`. Unified reader (`oil_data_ingest.sunsirs.unify.load_unified_prices`) prefers daily on `(product, date)` and fills gaps from history.

## JLC / China BBG (Bloomberg)

Config: `config/jlc_cracks.yaml` (multi-group ticker registry). Uses `desk_core.bloomberg` — **B-PIPE first**, falls back to desktop Terminal.

```powershell
python scripts/fetch_jlc_cracks.py
python scripts/fetch_jlc_cracks.py --backfill-days 365
```

Landing table: `data/processed/jlc/cracks.parquet` (filter on `group`)  
Upsert key: `(source, ticker, date)`. Empty store → 365d backfill; later runs → 90d refresh.

Export arb DES (RMB/mt): SOE = FOB Singapore − Sinopec Guangzhou ex-ref after tax; indie = FOB Singapore − FOB East China after tax.

Requires sibling `desk_core` on `PYTHONPATH` or `pip install -e ../desk_core` (and Bloomberg entitlement).

## Scheduling

Morning runner (SunSirs + JLC):

```text
scripts\run_morning.bat
```

**Windows Task Scheduler** (example **09:20** weekdays, before `desk_reports` @ 09:30):

| Field | Value |
|-------|--------|
| Program/script | `...\oil_data_ingest\scripts\run_morning.bat` |
| Start in | `...\oil_data_ingest` |
| Trigger | Weekly — Mon–Fri |

```powershell
$bat = (Resolve-Path .\scripts\run_morning.bat).Path
schtasks /Create /F /TN "oil_data_ingest\morning_weekdays" `
  /TR "`"$bat`"" /SC WEEKLY /D MON,TUE,WED,THU,FRI /ST 09:20 `
  /RL LIMITED
```

Prefer pointing your existing 09:20 task at `run_morning.bat` so cracks refresh with spots.

## Sharing later

- **PM / OneDrive:** copy or sync `data/processed/` (or a CSV export) into a shared folder — avoid two writers on the same parquet.
- **Snowflake:** add a thin loader that upserts the same tidy schema; keep this repo as the scrape owner.

## Layout

```
config/sunsirs.yaml
config/jlc_cracks.yaml
oil_data_ingest/sunsirs/          # daily UK scrape + /dj/ backfill modules
oil_data_ingest/jlc/
scripts/fetch_sunsirs.py
scripts/backfill_sunsirs_dj.py
scripts/build_sunsirs_product_dim.py
scripts/validate_sunsirs_overlap.py
scripts/fetch_jlc_cracks.py
scripts/run_morning.bat
data/reference/sunsirs_ppid_catalog.csv
data/processed/sunsirs/prices.parquet
data/processed/sunsirs/benchmark_history.parquet
data/processed/sunsirs/product_dim.parquet
data/processed/jlc/cracks.parquet
```
