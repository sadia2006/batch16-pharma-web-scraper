##############################################################################
# Script Name   : scrape_pharma_catalog.py
# Objective     : Extract, normalize and load drug catalog data.
# Created By    : Sadia
# Created Date  : 21-12-2026
# Modified By   : Sadia
# Modified Date : 21-12-2026
# Comments      : Batch 16 - Python Task 5
##############################################################################

# Pseudocode
# Read settings, start logging, connect and initialize the table.
# Parse every page, normalize the cards and back up unique SKUs.
# Replace the catalog and verify the count before committing.

import configparser
import logging
import re
from pathlib import Path

import pandas as pd
import requests
from bs4 import BeautifulSoup
from sqlalchemy import URL, create_engine, text


# 1. Configuration and logging
ROOT = Path(__file__).resolve().parents[1]
TIME_FORMAT = "%d/%m/%Y %H:%M:%S"


def configure():
    config = configparser.ConfigParser(interpolation=None)
    with (ROOT / "config/settings.ini").open(encoding="utf-8") as settings:
        config.read_file(settings)

    folder = ROOT / config["paths"]["log_dir"]
    folder.mkdir(parents=True, exist_ok=True)
    log_path = next(folder.glob("scrape_pharma_catalog_????????_??????.log"), None)
    if log_path is None:
        log_path = folder / f"scrape_pharma_catalog_{pd.Timestamp.now():%Y%m%d_%H%M%S}.log"

    logging.basicConfig(
        level=logging.INFO, format="%(message)s", force=True,
        handlers=[logging.StreamHandler(), logging.FileHandler(log_path, encoding="utf-8")],
    )
    return config


# 2. Database connection
def connect(db):
    url = URL.create(
        "postgresql+psycopg2", username=db["user"], password=db["password"],
        host=db["host"], port=db.getint("port"), database=db["dbname"],
    )
    engine = create_engine(url)
    with engine.connect() as conn:
        conn.execute(text("SELECT 1"))
    return engine


# 3. Schema initialization
def initialize_table(engine, sql_file):
    with engine.begin() as conn:
        conn.execute(text(sql_file.read_text(encoding="utf-8")))


# 4. HTML fetching and parsing
def fetch_page(settings, page):
    if settings.getboolean("use_local_files"):
        return (ROOT / settings["local_html_dir"] / page).read_text(encoding="utf-8")

    url = settings["base_url"].rstrip("/") + "/" + page
    try:
        response = requests.get(url, timeout=settings.getfloat("request_timeout_sec"))
        response.raise_for_status()
        return response.content
    except requests.RequestException as error:
        raise RuntimeError(f"Cannot fetch {page}: {error}") from error


def field(card, selector):
    tag = card.select_one(selector)
    return tag.get_text(" ", strip=True) if tag else ""


def parse_page(html, page):
    cards = BeautifulSoup(html, "html.parser").select("div.drug-card")
    if not cards:
        raise ValueError(f"No drug cards in {page}")

    records = []
    for card in cards:
        record = {
            "sku_code": card.get("data-sku", "").strip().upper(),
            "drug_name": field(card, "h2.drug-name"),
            "therapeutic_area": field(card, "span.therapeutic-area"),
            "dosage_form": field(card, "span.dosage-form"),
            "unit_price_usd": field(card, "span.unit-price"),
            "requires_cold_chain": "cold-chain" in field(card, "span.storage-tag").lower(),
            "stock_status": field(card, "span.stock-status").upper(),
            "manufacturer": field(card, "span.manufacturer") or "UNKNOWN",
            "source_page": page,
        }
        for key, value in record.items():
            if value == "":
                raise ValueError(f"Missing {key} in {page}")
        records.append(record)
    return records


# 5. Data normalization and CSV export
def normalize(records):
    frame = pd.DataFrame(records)
    frame["unit_price_usd"] = [
        round(float(re.sub(r"[^0-9.]", "", price)), 2)
        for price in frame["unit_price_usd"]
    ]
    return frame.drop_duplicates(subset=["sku_code"], keep="first")


def export_csv(frame, path):
    path.parent.mkdir(parents=True, exist_ok=True)
    frame.to_csv(path, index=False, float_format="%.2f", encoding="utf-8")


# 6. Database loading and verification
def load_catalog(engine, frame):
    with engine.begin() as conn:
        conn.execute(text("TRUNCATE TABLE stg_scraped_drug_catalog"))
        frame.to_sql("stg_scraped_drug_catalog", con=conn, if_exists="append", index=False)
        total, cold, unknown = conn.execute(text("""
            SELECT COUNT(*),
                   COUNT(*) FILTER (WHERE requires_cold_chain),
                   COUNT(*) FILTER (WHERE manufacturer = 'UNKNOWN')
            FROM stg_scraped_drug_catalog
        """)).one()
        if total != len(frame):
            raise ValueError(f"Expected {len(frame)} rows, found {total}")
    return total, cold, unknown


def main():
    started = pd.Timestamp.now()
    step = 1
    try:
        config = configure()
        logging.info("scrape_pharma_catalog.py started at %s", started.strftime(TIME_FORMAT))
        logging.info("step_1: Reading configuration file")
        paths = config["paths"]
        settings = config["scraping"]
        pages = [name.strip() for name in settings["page_files"].split(",")]
        logging.info("step_1 completed successfully.")

        step = 2
        logging.info("step_2: Connecting to PostgreSQL")
        engine = connect(config["database"])
        logging.info("step_2 completed successfully.")

        step = 3
        logging.info("step_3: Initializing stg_scraped_drug_catalog")
        initialize_table(engine, ROOT / paths["sql_init_file"])
        logging.info("step_3 completed successfully.")

        step = 4
        logging.info("step_4: Reading and parsing HTML pages")
        records = []
        for page in pages:
            records.extend(parse_page(fetch_page(settings, page), page))
        logging.info("step_4 completed successfully. HTML pages parsed: %d | Drug records extracted: %d",
                     len(pages), len(records))

        step = 5
        logging.info("step_5: Normalizing drug records and exporting CSV")
        frame = normalize(records)
        export_csv(frame, ROOT / paths["output_csv"])
        logging.info("step_5 completed successfully. Duplicates removed: %d | CSV records exported: %d",
                     len(records) - len(frame), len(frame))

        step = 6
        logging.info("step_6: Loading and validating stg_scraped_drug_catalog")
        total, cold, unknown = load_catalog(engine, frame)
        logging.info("step_6 completed successfully. Records loaded: %d | Records verified: %d | Cold-chain: %d "
                     "| Ambient: %d | Unknown manufacturer: %d",
                     len(frame), total, cold, total - cold, unknown)
    except Exception as error:
        logging.error("step_%d failed: %s", step, error)
        logging.error("scrape_pharma_catalog.py failed at %s\n", pd.Timestamp.now().strftime(TIME_FORMAT))
        return 1

    logging.info("scrape_pharma_catalog.py completed at %s\n", pd.Timestamp.now().strftime(TIME_FORMAT))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
