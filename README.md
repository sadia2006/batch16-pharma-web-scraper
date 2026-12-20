# Specialty drug catalog scraper

Batch 16 · Python Task 5

The script reads two HTML pages, normalizes product details, keeps the first record per SKU and exports a CSV. It creates the staging table if needed and replaces its contents in one PostgreSQL transaction. A failed page stops processing before export. An insert or count failure rolls back the table replacement. The CSV represents the extracted data and is written before the transaction.

## Run in PowerShell

Use Python 3.12 and an existing PostgreSQL 17 database with permission to create and reload the staging table. From the project root, check the dependencies and install any missing packages.

```powershell
python -m pip show requests beautifulsoup4 pandas SQLAlchemy psycopg2-binary
python -m pip install -r requirements.txt
if (!(Test-Path config/settings.ini)) { Copy-Item config/settings.example.ini config/settings.ini }
```

Set the database credentials in the ignored local INI file before running.

```powershell
python src/scrape_pharma_catalog.py
```

Local mode reads UTF-8 files under `data/incoming/html_catalog`. For HTTP mode, serve only that directory in another terminal.

```powershell
python -m http.server 8000 --bind 127.0.0.1 --directory data/incoming/html_catalog
```

Set `base_url = http://127.0.0.1:8000` and `use_local_files = false`. After testing, stop the server with Ctrl+C and restore local mode.

## Verify

Expect five rows in `output/scraped_drug_catalog.csv` and `stg_scraped_drug_catalog`. Four products require cold storage. SKU-NEU-104 defaults to UNKNOWN.

```sql
SELECT sku_code, unit_price_usd, requires_cold_chain, manufacturer, source_page
FROM stg_scraped_drug_catalog ORDER BY sku_code;
```

The custom logging requirement overrides the PDF's web_scraper.log format. Each run appends plain console messages and execution timestamps to one `scrape_pharma_catalog_YYYYMMDD_HHMMSS.log` under the configured `log_dir`.
