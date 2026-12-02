# Yamaha Spare Parts — Medallion Data Pipeline

A Databricks pipeline that turns raw SAP ERP extracts for a motorcycle spare-parts distributor into **bronze, silver and gold** Delta tables, ready for analytics, dashboards and machine-learning training. The gold layer feeds the demand-forecasting engine in [Enterprise-Spare-Parts-AI](https://github.com/Saminda44/Enterprise-Spare-Parts-AI).

> **Data notice:** this repository contains code only. No source data, query outputs or business records are included. Notebooks are committed with outputs cleared, and storage locations are read from a config file that is not under version control.

## Architecture

```
Google Drive (raw SAP exports)
        │  1_setup/gdrive_to_raw_volume_sync   incremental copy of new/changed files
        ▼
Unity Catalog volume  /Volumes/yamaha-catalog/source_data/raw/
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
```

## Repository layout

| Path | Purpose |
|---|---|
| `1_setup/00_create_catalog_and_schemas.ipynb` | Creates the `bronze`, `silver` and `gold` schemas in Unity Catalog |
| `1_setup/gdrive_to_raw_volume_sync.ipynb` | Syncs new and changed files from Google Drive into the raw volume and logs every copy |
| `2_medallion_processing_dim/1_dim_bronze.ipynb` | Loads raw extracts into bronze Delta tables with explicit schemas |
| `2_medallion_processing_dim/1_dim_silver.ipynb` | Cleans and standardises bronze into silver |
| `2_medallion_processing_dim/1_dim_gold.ipynb` | Builds analysis-ready gold tables |
| `config/gdrive_folders.example.json` | Template for the Drive folder mapping (the real file is git-ignored) |

## Tech stack

Databricks · PySpark · Delta Lake · Unity Catalog (volumes, Google Drive connection) · SQL

## Running it

1. In Databricks, create the Unity Catalog connection `gdrive_yamaha` (type: Google Drive).
2. Copy `config/gdrive_folders.example.json` to `/Volumes/yamaha-catalog/source_data/config/gdrive_folders.json` and fill in your folder IDs.
3. Run the notebooks in order: `00_create_catalog_and_schemas` → `gdrive_to_raw_volume_sync` → `1_dim_bronze` → `1_dim_silver` → `1_dim_gold`.

## License

[MIT](LICENSE)
