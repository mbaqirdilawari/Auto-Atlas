"""Download NHTSA owner complaints for every model in the NHTSA catalog.

Usage:

    python -m src.ingest_nhtsa_complaints            # all catalog models
    python -m src.ingest_nhtsa_complaints --limit 5  # quick trial run

Reads data/processed/nhtsa_model_catalog.csv (one row per make/year/NHTSA
model name) and writes two new files:

    data/processed/complaints_clean.csv            one row per complaint x component
    data/processed/complaints_lookup_status.csv    one row per make/model/year lookup

Raw API responses (including the complaint text) are cached in
data/raw/nhtsa_complaints_cache, which git ignores. A second run reads the
cache and makes no API calls, and an interrupted run picks up where it stopped.

This script only creates the files above. It does not change any other file.
"""

import argparse
import json
import re
import time
from hashlib import sha256
from pathlib import Path

import polars as pl
import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

API_URL = "https://api.nhtsa.gov/complaints/complaintsByVehicle"

CATALOG_FILE = Path("data/processed/nhtsa_model_catalog.csv")
OUTPUT_FILE = Path("data/processed/complaints_clean.csv")
AUDIT_FILE = Path("data/processed/complaints_lookup_status.csv")
CACHE_DIR = Path("data/raw/nhtsa_complaints_cache")

# Several components in one complaint are joined by a comma with NO space:
#   "STEERING,SERVICE BRAKES,ENGINE"
# Some component names contain a comma followed by a space:
#   "SERVICE BRAKES, HYDRAULIC,AIR BAGS" -> ["SERVICE BRAKES, HYDRAULIC", "AIR BAGS"]
# So split only on a comma that is not followed by a space.
COMPONENT_SPLIT = re.compile(r",(?! )")

OUTPUT_SCHEMA = {
    "odi_number": pl.Int64,
    "make": pl.String,
    "model": pl.String,
    "year": pl.Int64,
    "component": pl.String,
    "received_date_raw": pl.String,
    "incident_date_raw": pl.String,
    "crash": pl.Boolean,
    "fire": pl.Boolean,
    "injuries": pl.Int64,
    "deaths": pl.Int64,
}


def split_components(text):
    """Split the API's components string into a list of component names.

    Returns [None] when the complaint names no component, so the complaint
    still counts once.
    """
    if not text or not str(text).strip():
        return [None]

    parts = []
    for part in COMPONENT_SPLIT.split(str(text)):
        part = part.strip()
        if part and part not in parts:  # keep order, drop repeats
            parts.append(part)
    return parts or [None]


def _flag(value):
    """The API sends true/false; older responses used 'Y'/'N'."""
    if isinstance(value, bool):
        return value
    return str(value).strip().upper() in {"Y", "YES", "TRUE", "1"}


def _count(value):
    """Injury and death counts; missing or invalid values count as 0."""
    try:
        return max(int(value), 0)
    except (TypeError, ValueError):
        return 0


def complaint_models(record, make, model, year):
    """The model names a complaint is actually about, from its products list.

    A lookup also returns complaints NHTSA recorded under a related name:
    asking for 'A3 CABRIOLET' 2020 returns complaints recorded as 'A3' 2020.
    And one complaint can name two cars. The products list says which cars
    it is about, so that is used. Only cars of the looked-up make and year
    are kept (other cars are covered by their own lookups). If the list names
    none, the looked-up name is used.
    """
    found = []
    for product in record.get("products") or []:
        if str(product.get("type", "")).strip().lower() != "vehicle":
            continue
        try:
            product_year = int(product.get("productYear"))
        except (TypeError, ValueError):
            continue
        product_make = str(product.get("productMake") or "").strip().upper()
        product_model = str(product.get("productModel") or "").strip()
        if (
            product_make == make.strip().upper()
            and product_year == year
            and product_model
            and product_model not in found
        ):
            found.append(product_model)
    return found or [model]


def complaint_rows(record, make, model, year):
    """Turn one API complaint into one row per car model x component."""
    odi = record.get("odiNumber")
    if odi is None:
        return []

    shared = {
        "odi_number": int(odi),
        "make": make,
        "year": year,
        # dateComplaintFiled is when NHTSA received the complaint. This is the
        # date a model may use: it was public from that day on. The incident
        # date can be much earlier than the filing date.
        "received_date_raw": record.get("dateComplaintFiled"),
        "incident_date_raw": record.get("dateOfIncident"),
        "crash": _flag(record.get("crash")),
        "fire": _flag(record.get("fire")),
        "injuries": _count(record.get("numberOfInjuries")),
        "deaths": _count(record.get("numberOfDeaths")),
    }
    return [
        {**shared, "model": name, "component": component}
        for name in complaint_models(record, make, model, year)
        for component in split_components(record.get("components"))
    ]


def clean_complaints(rows):
    """Build the output table: parse dates, drop exact repeats, sort."""
    df = pl.DataFrame(rows, schema=OUTPUT_SCHEMA)
    return (
        df.with_columns(
            pl.col("received_date_raw")
            .str.strptime(pl.Date, format="%m/%d/%Y", strict=False)
            .alias("received_date"),
            pl.col("incident_date_raw")
            .str.strptime(pl.Date, format="%m/%d/%Y", strict=False)
            .alias("incident_date"),
        )
        .drop("received_date_raw", "incident_date_raw")
        .unique(subset=["odi_number", "make", "model", "year", "component"])
        .select(
            "odi_number",
            "make",
            "model",
            "year",
            "component",
            "received_date",
            "incident_date",
            "crash",
            "fire",
            "injuries",
            "deaths",
        )
        .sort(["make", "model", "year", "odi_number", "component"], nulls_last=True)
    )


def fetch_complaints(session, make, model, year):
    """Fetch complaints and cache successful or empty responses."""

    key = f"complaints|{make}|{model}|{year}"
    cache_file = CACHE_DIR / (sha256(key.encode()).hexdigest() + ".json")

    if cache_file.exists():
        return json.loads(cache_file.read_text()), True

    response = session.get(
        API_URL,
        params={"make": make, "model": model, "modelYear": year},
        timeout=30,
    )

    try:
        payload = response.json()
    except ValueError:
        response.raise_for_status()
        raise ValueError(f"Invalid JSON response for {key}")

    if not isinstance(payload, dict):
        raise ValueError(f"Unexpected response for {key}")

    results = payload.get("results", payload.get("Results"))
    count = payload.get("count", payload.get("Count"))

    # Like the recalls API, an empty lookup can come back as HTTP 400.
    if response.status_code == 400:
        if not (results == [] and str(count) == "0"):
            response.raise_for_status()
    else:
        response.raise_for_status()

    if not isinstance(results, list):
        raise ValueError(f"Invalid complaint results for {key}")

    status = "returned_records" if results else "empty_or_unmatched"
    cached_data = {"lookup_status": status, "results": results}

    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    cache_file.write_text(json.dumps(cached_data))

    time.sleep(0.2)  # be polite to the public API

    return cached_data, False


def ingest_nhtsa_complaints(limit=None):
    """Retrieve complaints for every make/model/year in the NHTSA catalog."""

    targets = (
        pl.read_csv(CATALOG_FILE)
        .select(
            "make",
            pl.col("nhtsa_model").alias("model"),
            "year",
        )
        .unique()
        .sort(["make", "model", "year"])
    )
    if limit:
        targets = targets.head(limit)

    rows = []
    audit = []
    cache_hits = 0

    print(f"Starting {targets.height} NHTSA complaint lookups")

    retry_policy = Retry(
        total=3,
        backoff_factor=1,
        status_forcelist=[429, 500, 502, 503, 504],
        allowed_methods=["GET"],
    )
    adapter = HTTPAdapter(max_retries=retry_policy)

    with requests.Session() as session:
        session.mount("https://", adapter)

        for index, target in enumerate(targets.iter_rows(named=True), start=1):
            make = target["make"]
            model = target["model"]
            year = int(target["year"])

            data, from_cache = fetch_complaints(session, make, model, year)
            if from_cache:
                cache_hits += 1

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
                rows.extend(complaint_rows(record, make, model, year))

            if index % 25 == 0 or index == targets.height:
                print(
                    f"Completed {index}/{targets.height} lookups; "
                    f"complaint rows collected: {len(rows):,}"
                )

    OUTPUT_FILE.parent.mkdir(parents=True, exist_ok=True)
    audit_df = pl.DataFrame(audit)
    audit_df.write_csv(AUDIT_FILE)

    if not rows:
        raise ValueError("No complaints retrieved. Check the lookup status file.")

    df = clean_complaints(rows)

    # Data validation
    assert df.height > 0
    assert df["odi_number"].null_count() == 0
    assert df["year"].is_between(2020, 2025).all()

    df.write_csv(OUTPUT_FILE)

    print("\nNHTSA COMPLAINTS INGESTION COMPLETE")
    print(f"Lookup targets:            {targets.height:,}")
    print(f"Read from cache:           {cache_hits:,}")
    print(f"Complaints (unique ODI):   {df['odi_number'].n_unique():,}")
    print(f"Rows (complaint x part):   {df.height:,}")
    print(f"Missing received dates:    {df['received_date'].null_count():,}")

    print("\nComplaints by manufacturer:")
    print(df.group_by("make").agg(pl.col("odi_number").n_unique()).sort("make"))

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
    ingest_nhtsa_complaints(limit=args.limit)


if __name__ == "__main__":
    main()
