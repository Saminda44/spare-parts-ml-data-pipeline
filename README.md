# Spare Parts — Medallion Data Pipeline

[![CI](https://github.com/Saminda44/spare-parts-ml-data-pipeline/actions/workflows/ci.yml/badge.svg)](https://github.com/Saminda44/spare-parts-ml-data-pipeline/actions/workflows/ci.yml) ![Python 3.12](https://img.shields.io/badge/python-3.12-blue) [![License: MIT](https://img.shields.io/badge/license-MIT-green)](LICENSE) [![Part of Spare Parts AI](https://img.shields.io/badge/portfolio-Spare%20Parts%20AI-17314f)](https://github.com/Saminda44/spare-parts-ai)

A Databricks pipeline that turns raw SAP ERP extracts for a motorcycle spare-parts
distributor into **bronze, silver and gold** Delta tables, ready for analytics,
dashboards and machine-learning training. A quality layer then checks the gold tables,
resolves part-number supersession chains, and stops a broken export from reaching the
models.

This is Layer 0 of the [Spare Parts AI portfolio](https://github.com/Saminda44/spare-parts-ai):
every analytics and ML project there reads the gold tables this pipeline produces. The
production planning system it fed is private (company code). The portfolio projects are
public re-implementations that run on demo data or on these gold tables.

> **Data notice:** this repository contains code only. No source data, query outputs or
> business records are included. Notebooks are committed with outputs cleared, and
> storage locations are read from a config file that is not under version control.

## Architecture

```
Google Drive (raw SAP exports)
        │  1_setup/gdrive_to_raw_volume_sync   incremental copy of new/changed files
        ▼
Unity Catalog volume  /Volumes/<catalog>/source_data/raw/
        │  2_medallion_processing_dim/1_dim_bronze   typed schemas, raw → Delta
        ▼
bronze.*   brz_current_stock, brz_dealers, brz_on_orders, brz_spareparts_orders,
           brz_spareparts_sales, brz_supersession, brz_uio, brz_unit_sales
        │  1_dim_silver   cleaning, standardised column names, type fixes
        ▼
silver.*   slv_* (one table per source)
        │  1_dim_gold   business logic: dealer enrichment, sale/return/credit typing,
        ▼             split by product line (MC parts, OBM, tyres, lubricants, batteries)
gold.*     gld_mc_spareparts_orders/sales, gld_obm_spareparts_orders/sales,
           gld_tyre_*, gld_lubricant_*, gld_battery_*, gld_stock_position, gld_uio, gld_unit_sales
        │  3_quality/quality_checks   checks + supersession chains; fails on errors
        ▼
gold.quality_report (one row per check per run),  gold.gld_supersession_chain
```

## Quality layer (`src/quality`)

The checks are plain Python on pandas DataFrames, so the same code runs in Databricks
(`3_quality/quality_checks.py`), locally on exported gold tables, and in the tests.

| Check | Table | Why |
|---|---|---|
| Required columns present | all | A renamed SAP column should fail loudly, not quietly fill with nulls |
| Keys never empty, keys unique | orders, stock, unit sales | Duplicated lines double-count demand (an export run twice) |
| Quantities are numbers ≥ 0 | orders | SAP exports quantities as text ("1,500"); unparseable or negative values corrupt sums |
| Dates readable and in range | orders, unit sales | One bad date can silently drop a row from a monthly total |
| `Sales_Type` in Sale / Credit / Cash / Returned | orders | Returned lines are not demand; an unknown type would be counted as one |
| Dealer codes found in the dealer list | orders | Always reported; an error below 98% matched (a broken join), a warning above |
| Row counts reconcile between layers | orders | Rows lost in a join, or multiplied by one, are the most common silent pipeline bug |

Every result reports how many rows failed and shows examples. `run_checks` publishes clean
tables: duplicates collapsed, rows with unreadable quantities or dates moved to
`quarantine/` with the reason. Downstream projects read only the published tables.

**Supersession chains** (`supersession.py`). Old part numbers are listed against their
replacements in the `1st`–`10th_Supersede` columns. The module builds a graph
(old → new), resolves every number to the end of its chain, and **reports** defects
instead of silently picking an answer:
- **loops:** A → B → A, where "latest" is undefined;
- **conflicts:** one old number replaced by two different parts;
- **dangling:** a latest number that is not a material;
- **disagreements:** cases where the stated `Latest_SS` differs from the resolved chain.

The result is the `gld_supersession_chain` table, so a renumbered part keeps its demand
history.

### Demo run

Real exports can't be published, so `quality/demo.py` generates a small, consistent set
of gold tables: 60 dealers, 300 parts (10% renumbered), 44 months of orders, stock
position with open orders, and 10 years of motorcycle sales. It plants the defects real
exports have:

```bash
pip install -e ".[dev]"
python -m quality.run_checks --demo --out gold_demo
```

| Planted defect | Caught as |
|---|---|
| 15 order lines exported twice | 30 rows fail "key is unique"; 15 quarantined |
| A negative quantity, an unreadable date | Quarantined with the reason |
| 25 lines from an unknown dealer (0.3%) | Warning, with the dealer code shown |
| A supersession loop and a conflict | 1 loop and 1 conflict in the report |

That is 17 order lines quarantined, and every planted defect found. The portfolio hub
runs the whole chain of projects on these published demo tables.

On real data: export the gold tables (Parquet or CSV) and run
`python -m quality.run_checks --gold <folder> --out <folder>`.

## Repository layout

| Path | Purpose |
|---|---|
| `1_setup/00_create_catalog_and_schemas.ipynb` | Creates the `bronze`, `silver` and `gold` schemas in Unity Catalog |
| `1_setup/gdrive_to_raw_volume_sync.ipynb` | Syncs new and changed files from Google Drive into the raw volume and logs every copy |
| `2_medallion_processing_dim/1_dim_bronze.ipynb` | Loads raw extracts into bronze Delta tables with explicit schemas |
| `2_medallion_processing_dim/1_dim_silver.ipynb` | Cleans and standardises bronze into silver |
| `2_medallion_processing_dim/1_dim_gold.ipynb` | Builds analysis-ready gold tables |
| `3_quality/quality_checks.py` | Databricks notebook: checks, supersession chains, quality report; fails the job on errors |
| `src/quality/` | The check, supersession and demo code (tested locally) |
| `tests/` | 8 tests: every check, quarantine reasons, multi-step chains, loops and conflicts, the demo end to end |
| `config/gdrive_folders.example.json` | Template for the Drive folder mapping (the real file is git-ignored) |

## Tech stack

Databricks · PySpark · Delta Lake · Unity Catalog (volumes, Google Drive connection) ·
SQL · pandas · networkx · pytest

## Running it in Databricks

1. Create the Unity Catalog connection `gdrive_yamaha` (type: Google Drive).
2. Copy `config/gdrive_folders.example.json` to
   `/Volumes/<catalog>/source_data/config/gdrive_folders.json` and fill in your folder IDs.
3. Run the notebooks in order: `00_create_catalog_and_schemas` → `gdrive_to_raw_volume_sync`
   → `1_dim_bronze` → `1_dim_silver` → `1_dim_gold` → `3_quality/quality_checks`.

The quality notebook is a thin wrapper around `src/quality`. That code is tested locally.
The notebook itself (Spark reads and Delta writes) has not been run outside Databricks.

## Next steps

- Run the quality checks between bronze and silver too, not only on gold.
- Orchestrate the notebooks as one Databricks Job (or an Asset Bundle), so the quality
  step gates every run.
- Load incrementally with Delta `MERGE` instead of overwriting each table.
- The notebook names say `1_dim_*`, but orders and sales are fact tables; renaming the
  folder would make the model clearer.

## License

[MIT](LICENSE)
