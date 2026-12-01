"""Download NHTSA's complete recall file and keep the recalls for our cars.

Usage:

    python -m src.ingest_nhtsa_recalls_flat            # download once, then reuse the copy
    python -m src.ingest_nhtsa_recalls_flat --refresh  # download a fresh copy first

Why this exists: the per-car recall API (src.ingest_nhtsa_recalls_full) only
finds a recall when the model name is spelled the way the recall was filed.
For some makes and years NHTSA's own model catalog uses a different spelling,
so whole groups of cars came back empty and looked recall-free. Examples from
recalls_full_lookup_status.csv: 0 of 30 Audi models for 2022, 0 of 14 Lexus
models for 2023, 1 of 40 Mercedes-Benz models for 2023. The earlier lookups in
recalls_clean.csv found two 2023 recalls under "GLC300" that the catalog name
"GLC-CLASS" does not return.

NHTSA's bulk recall file lists every recall under every name it was filed
with, so nothing depends on guessing spellings. It also has the campaign size
(POTAFF) and who influenced the recall (MFR or ODI), which the API data lacks.

Source: FLAT_RCL_POST_2010.zip, every recall since 2010, updated daily.
Field list: https://static.nhtsa.gov/odi/ffdd/rcl/RCL.txt

Writes two files and changes nothing else:

    data/raw/FLAT_RCL_POST_2010.zip   the download (data/raw/ is ignored by git)
    data/processed/recalls_flat.csv   one row per campaign x make x model x year x component

The API downloads (recalls_full.csv and recalls_clean.csv) are kept as an
independent check: every campaign they found should also be in the bulk file,
with the same report date.
"""

import argparse
import io
import zipfile
from pathlib import Path

import polars as pl
import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

ROOT = Path(__file__).resolve().parent.parent
RAW_FILE = ROOT / "data" / "raw" / "FLAT_RCL_POST_2010.zip"
OUTPUT_FILE = ROOT / "data" / "processed" / "recalls_flat.csv"
VEHICLES_FILE = ROOT / "data" / "processed" / "vehicles_clean.csv"
API_FILES = [
    ROOT / "data" / "processed" / "recalls_full.csv",
    ROOT / "data" / "processed" / "recalls_clean.csv",
]
URL = "https://static.nhtsa.gov/odi/ffdd/rcl/FLAT_RCL_POST_2010.zip"

# Tab-separated, no header row. Field order from NHTSA's RCL.txt. Only the
# fields up to CORRECTIVE_ACTION are read; any newer fields after them are
# ignored, so additions at the end of the file don't break anything.
FIELDS = [
    "RECORD_ID",
    "CAMPNO",
    "MAKETXT",
    "MODELTXT",
    "YEARTXT",
    "MFGCAMPNO",
    "COMPNAME",
    "MFGNAME",
    "BGMAN",
    "ENDMAN",
    "RCLTYPECD",
    "POTAFF",
    "ODATE",
    "INFLUENCED_BY",
    "MFGTXT",
    "RCDATE",
    "DATEA",
    "RPNO",
    "FMVSS",
    "DESC_DEFECT",
    "CONEQUENCE_DEFECT",  # NHTSA's own spelling
    "CORRECTIVE_ACTION",
]
REQUIRED = FIELDS.index("RCDATE") + 1  # a row must reach RCDATE to be usable

OUTPUT_KEY = ["campaign_number", "make", "model", "year", "component"]


# ---------------------------------------------------------------------------
# Reading
# ---------------------------------------------------------------------------
def read_flat_zip(path):
    """Read the .txt inside the zip into a DataFrame of strings, one column per field."""
    with zipfile.ZipFile(path) as zf:
        members = [m for m in zf.namelist() if m.lower().endswith(".txt")]
        if len(members) != 1:
            raise ValueError(f"Expected one .txt file in {path}, found {members}")
        data = zf.read(members[0])

    raw = pl.read_csv(
        io.BytesIO(data),
        separator="\t",
        has_header=False,
        quote_char=None,  # recall text contains quote marks; tabs are the only separator
        infer_schema=False,  # keep everything as text; types are set below
        encoding="utf8-lossy",
        truncate_ragged_lines=True,
    )
    return name_fields(raw)


def name_fields(raw):
    """Give the positional columns their NHTSA names and trim spaces."""
    if raw.width < REQUIRED:
        raise ValueError(
            f"The recall file has {raw.width} columns; at least {REQUIRED} are needed. "
            "Check the field list in RCL.txt."
        )
    used = raw.columns[: len(FIELDS)]
    df = raw.select(used).rename(dict(zip(used, FIELDS)))
    for name in FIELDS[len(used):]:
        df = df.with_columns(pl.lit(None, dtype=pl.String).alias(name))

    # Trim spaces, and turn empty text into null so "unknown" is never
    # mistaken for a value.
    df = df.with_columns(
        pl.when(pl.col(name).str.strip_chars().str.len_chars() > 0)
        .then(pl.col(name).str.strip_chars())
        .otherwise(None)
        .alias(name)
        for name in FIELDS
    )
    # Some copies of the file start with a header line; drop it if present.
    return df.filter(pl.col("CAMPNO").fill_null("") != "CAMPNO")


# ---------------------------------------------------------------------------
# Selecting our cars
# ---------------------------------------------------------------------------
def scope_from_vehicles(vehicles_clean):
    """Makes (UPPER -> our spelling) and model years covered by the EPA data."""
    makes = {m.upper(): m for m in vehicles_clean["make"].unique().to_list()}
    years = vehicles_clean["year"]
    return makes, int(years.min()), int(years.max())


def select_our_recalls(flat, makes, first_year, last_year):
    """Vehicle recalls for our makes and model years, in our column names."""
    make_upper = pl.col("MAKETXT").str.to_uppercase()
    year = pl.col("YEARTXT").cast(pl.Int64, strict=False)  # '9999' and blanks drop out below

    return (
        flat.filter(
            (pl.col("RCLTYPECD") == "V")
            & make_upper.is_in(list(makes))
            & year.is_between(first_year, last_year)
        )
        .select(
            pl.col("CAMPNO").alias("campaign_number"),
            make_upper.replace_strict(makes, return_dtype=pl.String).alias("make"),
            pl.col("MODELTXT").alias("model"),
            year.alias("year"),
            pl.col("COMPNAME").alias("component"),
            pl.col("RCDATE").str.strptime(pl.Date, "%Y%m%d", strict=False).alias("report_date"),
            pl.col("POTAFF").cast(pl.Int64, strict=False).alias("vehicles_affected"),
            pl.col("INFLUENCED_BY").alias("influenced_by"),
            pl.col("MFGCAMPNO").alias("mfr_campaign_number"),
            pl.col("DESC_DEFECT").alias("summary"),
            pl.col("CONEQUENCE_DEFECT").alias("consequence"),
            pl.col("CORRECTIVE_ACTION").alias("remedy"),
        )
        .unique(subset=OUTPUT_KEY, keep="first", maintain_order=True)
        .sort(OUTPUT_KEY, nulls_last=True)
    )


# ---------------------------------------------------------------------------
# Checks
# ---------------------------------------------------------------------------
def validate(df):
    """Stop with a clear message if the data doesn't look like recalls.

    The file has no header, so a change in NHTSA's field order would shift
    every column. These checks catch that instead of writing wrong data.
    """
    if df.height == 0:
        raise ValueError("No recalls kept. Check the makes, years and RCLTYPECD filter.")

    # Usually digits ('21V198000'), but NHTSA also uses letters when it runs
    # out of numbers in a year ('21V00J000', a real 2022 Mercedes-Benz recall).
    bad_ids = df.filter(~pl.col("campaign_number").str.contains(r"^\d{2}V[0-9A-Z]{6}$"))
    if bad_ids.height:
        raise ValueError(
            f"{bad_ids.height} campaign numbers don't look like '21V198000', "
            f"e.g. {bad_ids['campaign_number'].head(3).to_list()}. The field order may have changed."
        )

    if df["report_date"].null_count():
        raise ValueError(f"{df['report_date'].null_count()} rows have no readable report date (RCDATE).")

    # The campaign number starts with the year NHTSA received the report.
    prefix_year = 2000 + pl.col("campaign_number").str.slice(0, 2).cast(pl.Int32)
    off = df.filter(prefix_year != pl.col("report_date").dt.year()).height
    if off > 0.05 * df.height:
        raise ValueError(
            f"{off} of {df.height} report dates disagree with their campaign number's year. "
            "RCDATE may be in the wrong column."
        )

    summary_length = df["summary"].drop_nulls().str.len_chars().median()
    if summary_length is None or summary_length < 40:
        raise ValueError(
            "The defect descriptions look too short to be real text. "
            "DESC_DEFECT may be in the wrong column; check RCL.txt."
        )


def compare_with_known(flat_recalls, known):
    """Check the bulk file against campaigns found by the API downloads.

    Returns (summary dict, DataFrame of known campaigns missing from the bulk file).
    """
    flat_dates = flat_recalls.select("campaign_number", "report_date").unique("campaign_number")
    known_dates = known.select(
        "campaign_number", pl.col("report_date").alias("known_date")
    ).unique("campaign_number")

    found = known_dates.join(flat_dates, on="campaign_number", how="inner")
    missing = known.join(flat_dates, on="campaign_number", how="anti")
    mismatched = found.filter(pl.col("report_date") != pl.col("known_date"))

    gap = (mismatched["known_date"] - mismatched["report_date"]).dt.total_days().abs()
    summary = {
        "known_campaigns": known_dates.height,
        "found_in_bulk_file": found.height,
        "date_mismatches": mismatched.height,
        "largest_date_gap_days": int(gap.max()) if mismatched.height else 0,
        "bulk_file_campaigns": flat_dates.height,
    }
    missing_campaigns = (
        missing.select("campaign_number", "make", "model", "year")
        .unique("campaign_number")
        .sort("campaign_number")
    )
    return summary, missing_campaigns


def read_known_campaigns(paths=API_FILES):
    """Campaign numbers and dates from the API downloads that exist on disk."""
    frames = [
        pl.read_csv(p, try_parse_dates=True).select(
            "campaign_number", "make", "model", "year", pl.col("report_date").cast(pl.Date)
        )
        for p in paths
        if Path(p).exists()
    ]
    return pl.concat(frames) if frames else None


# ---------------------------------------------------------------------------
# Download and run
# ---------------------------------------------------------------------------
def download(refresh=False, url=URL, target=RAW_FILE):
    """Download the zip unless a copy exists. Writes to a temp file first."""
    target = Path(target)
    if target.exists() and not refresh:
        print(f"Using the existing download: {target} (add --refresh for a new copy)")
        return target

    target.parent.mkdir(parents=True, exist_ok=True)
    temp = target.with_suffix(".part")
    retry_policy = Retry(
        total=3,
        backoff_factor=2,
        status_forcelist=[429, 500, 502, 503, 504],
        allowed_methods=["GET"],
    )
    print(f"Downloading {url}")
    with requests.Session() as session:
        session.mount("https://", HTTPAdapter(max_retries=retry_policy))
        with session.get(url, stream=True, timeout=120) as response:
            response.raise_for_status()
            with open(temp, "wb") as out:
                for chunk in response.iter_content(chunk_size=1 << 20):
                    out.write(chunk)

    if not zipfile.is_zipfile(temp):
        temp.unlink()
        raise ValueError(f"The download from {url} is not a zip file.")
    temp.replace(target)
    print(f"Saved {target} ({target.stat().st_size / 1e6:.1f} MB)")
    return target


def ingest_nhtsa_recalls_flat(refresh=False):
    zip_path = download(refresh=refresh)
    flat = read_flat_zip(zip_path)

    makes, first_year, last_year = scope_from_vehicles(pl.read_csv(VEHICLES_FILE))
    recalls = select_our_recalls(flat, makes, first_year, last_year)
    validate(recalls)
    recalls.write_csv(OUTPUT_FILE)

    campaigns = recalls.select("campaign_number", "vehicles_affected").unique("campaign_number")
    print("\nNHTSA BULK RECALL FILE COMPLETE")
    print(f"Rows in the bulk file:       {flat.height:,}")
    print(f"Rows kept:                   {recalls.height:,}  ({len(makes)} makes, {first_year}-{last_year}, vehicles only)")
    print(f"Campaigns kept:              {campaigns.height:,}")
    print(f"Report dates:                {recalls['report_date'].min()} to {recalls['report_date'].max()}")
    print(f"Campaign size known:         {campaigns['vehicles_affected'].is_not_null().sum():,} of {campaigns.height:,}")
    print(f"Saved:                       {OUTPUT_FILE.relative_to(ROOT)}")

    known = read_known_campaigns()
    if known is not None:
        summary, missing = compare_with_known(recalls, known)
        print("\nCheck against the API downloads (recalls_full.csv + recalls_clean.csv):")
        print(f"  API campaigns found in the bulk file: {summary['found_in_bulk_file']} of {summary['known_campaigns']}")
        print(
            f"  Report dates that disagree:           {summary['date_mismatches']}"
            f" (largest gap: {summary['largest_date_gap_days']} day(s))"
        )
        if missing.height:
            # Campaigns with an E in the number are equipment recalls (tires,
            # accessories), which this file leaves out on purpose.
            print("  API campaigns not in the bulk file:")
            print(missing)

        per_make = (
            recalls.group_by("make").agg(pl.col("campaign_number").n_unique().alias("campaigns_bulk"))
            .join(
                known.group_by("make").agg(pl.col("campaign_number").n_unique().alias("campaigns_api")),
                on="make",
                how="full",
                coalesce=True,
            )
            .fill_null(0)
            .sort("make")
        )
        print("\nCampaigns by make (bulk file vs API downloads):")
        print(per_make)


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--refresh", action="store_true", help="Download a fresh copy first")
    args = parser.parse_args()
    ingest_nhtsa_recalls_flat(refresh=args.refresh)


if __name__ == "__main__":
    main()
