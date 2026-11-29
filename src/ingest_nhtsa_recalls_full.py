"""Download NHTSA recalls for every model in the NHTSA catalog.

Usage:

    python -m src.ingest_nhtsa_recalls_full            # all catalog models
    python -m src.ingest_nhtsa_recalls_full --limit 5  # quick trial run

Why this exists: the recall download in src.ingest_nhtsa_targets looks up 372
names built from EPA trim names. NHTSA files many recalls under shorter names
(Lexus "ES", not "ES 350"), so some of those lookups come back empty and the
car looks recall-free. This script looks up every name in NHTSA's own catalog
(data/processed/nhtsa_model_catalog.csv) with the SAME download function,
imported from src.ingest_nhtsa_targets rather than copied, so both share one
cache (data/raw/nhtsa_cache, ignored by git) and one way of handling the API.

Writes two new files and changes nothing else:

    data/processed/recalls_full.csv                one row per campaign x car x component
    data/processed/recalls_full_lookup_status.csv  one row per make/model/year lookup

These are used for the Recall Radar labels. They are not loaded into the
shared recall tables; whether to do that is a team decision.
"""

import argparse

import polars as pl
import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from src.ingest_nhtsa_targets import fetch_recalls

CATALOG_FILE = "data/processed/nhtsa_model_catalog.csv"
EXISTING_FILE = "data/processed/recalls_clean.csv"
OUTPUT_FILE = "data/processed/recalls_full.csv"
AUDIT_FILE = "data/processed/recalls_full_lookup_status.csv"

ROW_SCHEMA = {
    "campaign_number": pl.String,
    "make": pl.String,
    "model": pl.String,
    "year": pl.Int64,
    "lookup_model": pl.String,
    "component": pl.String,
    "report_date_raw": pl.String,
}


def recall_model(record, make, model, year):
    """The model name a recall row is about.

    Uses the Make/Model/ModelYear the API returns with each recall when they
    agree with the lookup's make and year; otherwise the looked-up name.
    (The complaints API returns results filed under related names, so this
    keeps the same rule for recalls.)
    """
    result_make = str(record.get("Make") or "").strip().upper()
    result_model = str(record.get("Model") or "").strip()
    try:
        result_year = int(record.get("ModelYear"))
    except (TypeError, ValueError):
        result_year = None

    if result_model and result_make == make.strip().upper() and result_year == year:
        return result_model
    return model


def recall_rows(record, make, model, year):
    """Turn one API recall into a row (empty list if it has no campaign)."""
    campaign = record.get("NHTSACampaignNumber")
    if not campaign:
        return []
    return [
        {
            "campaign_number": str(campaign).strip(),
            "make": make,
            "model": recall_model(record, make, model, year),
            "year": year,
            "lookup_model": model,
            "component": record.get("Component"),
            "report_date_raw": record.get("ReportReceivedDate"),
        }
    ]


def clean_recalls(rows):
    """Parse dates, drop repeats (the same recall from two lookups), sort."""
    df = pl.DataFrame(rows, schema=ROW_SCHEMA)
    raw = pl.col("report_date_raw").str.strip_chars()
    return (
        df.with_columns(
            # The API sends day/month/year (as in src.ingest_nhtsa_targets);
            # ISO dates are accepted too, in case the format changes.
            pl.coalesce(
                raw.str.strptime(pl.Date, format="%d/%m/%Y", strict=False),
                raw.str.slice(0, 10).str.strptime(pl.Date, format="%Y-%m-%d", strict=False),
            ).alias("report_date")
        )
        .drop("report_date_raw")
        .unique(
            subset=["campaign_number", "make", "model", "year", "component"],
            keep="first",
            maintain_order=True,
        )
        .sort(["make", "model", "year", "campaign_number", "component"], nulls_last=True)
    )


def compare_with_existing(df, existing_file=EXISTING_FILE):
    """Campaigns per make: this download vs the existing recalls_clean.csv."""
    existing = pl.read_csv(existing_file)
    count = lambda d, name: d.group_by("make").agg(
        pl.col("campaign_number").n_unique().alias(name)
    )
    return (
        count(df, "campaigns_full")
        .join(count(existing, "campaigns_existing"), on="make", how="full", coalesce=True)
        .fill_null(0)
        .sort("make")
    )


def ingest_nhtsa_recalls_full(limit=None):
    targets = (
        pl.read_csv(CATALOG_FILE)
        .select("make", pl.col("nhtsa_model").alias("model"), "year")
        .unique()
        .sort(["make", "model", "year"])
    )
    if limit:
        targets = targets.head(limit)

    rows, audit, cache_hits = [], [], 0
    print(f"Starting {targets.height} NHTSA recall lookups")

    retry_policy = Retry(
        total=3,
        backoff_factor=1,
        status_forcelist=[429, 500, 502, 503, 504],
        allowed_methods=["GET"],
    )
    with requests.Session() as session:
        session.mount("https://", HTTPAdapter(max_retries=retry_policy))

        for index, target in enumerate(targets.iter_rows(named=True), start=1):
            make, model, year = target["make"], target["model"], int(target["year"])

            data, from_cache = fetch_recalls(session, make, model, year)
            cache_hits += from_cache
            results = data["results"]

            audit.append(
                {
                    "make": make,
                    "model": model,
                    "year": year,
                    "records_returned": len(results),
                    "lookup_status": data["lookup_status"],
                    "from_cache": from_cache,
                }
            )
            for record in results:
                rows.extend(recall_rows(record, make, model, year))

            if index % 25 == 0 or index == targets.height:
                print(f"Completed {index}/{targets.height} lookups; recall rows: {len(rows):,}")

    audit_df = pl.DataFrame(audit)
    audit_df.write_csv(AUDIT_FILE)

    if not rows:
        raise ValueError("No recalls retrieved. Check the lookup status file.")

    df = clean_recalls(rows)

    assert df.height > 0
    assert df["campaign_number"].null_count() == 0
    assert df["year"].is_between(2020, 2025).all()

    df.write_csv(OUTPUT_FILE)

    print("\nNHTSA FULL RECALL DOWNLOAD COMPLETE")
    print(f"Lookup targets:         {targets.height:,}")
    print(f"Read from cache:        {cache_hits:,}")
    print(f"Campaigns:              {df['campaign_number'].n_unique():,}")
    print(f"Rows:                   {df.height:,}")
    print(f"Missing report dates:   {df['report_date'].null_count():,}")
    print("\nCampaigns by make (this download vs existing recalls_clean.csv):")
    print(compare_with_existing(df))
    print("\nLookup statuses:")
    print(audit_df.group_by("lookup_status").len().sort("lookup_status"))


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument(
        "--limit",
        type=int,
        help="Only look up the first N catalog models (for a quick trial)",
    )
    args = parser.parse_args()
    ingest_nhtsa_recalls_full(limit=args.limit)


if __name__ == "__main__":
    main()
