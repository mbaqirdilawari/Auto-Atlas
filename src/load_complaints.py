"""Load data/processed/complaints_clean.csv into autoatlas.complaints.

Usage (DATABASE_URL must point at the database, as for src.load_postgres):

    python -m src.load_complaints --dry-run   # match and count, write nothing
    python -m src.load_complaints             # load

Run it AFTER `make load`. That command rebuilds vehicle_name_map from the
recall and EPA files and removes rows it did not create, including the
NHTSA_COMPLAINTS rows written here. Running this script again puts them back.

What it writes (it only adds or updates rows, it never deletes anything):
  complaints        one row per complaint x component x car
  vehicle_name_map  one NHTSA_COMPLAINTS row per NHTSA name that matched a car
  quarantine_rows   names that matched no car, rows with no received date
  pipeline_runs     one row per run (flow_name 'load_complaints')

It never creates or changes a car. A complaint is loaded only when its NHTSA
name matches a car that is already in autoatlas.vehicles. Names are linked
exactly the way Recall Radar links them (src.ml.data.link_names: the
'redundant ' clean-up, data/reference/model_aliases.csv, the matching rules
and the plug-in/electric guard), through src.build_db_tables.link_nhtsa_names
like the recall loader, so every car's complaint count in the database equals
the model's.
"""

import argparse
import json
from hashlib import sha256

import polars as pl
import psycopg

from src.build_db_tables import (
    PROCESSED_DIR,
    _confidence,
    _match_method,
    link_nhtsa_names,
    make_vehicle_id,
    resolve_nhtsa_name,
)
from src.load_postgres import connect, upsert

FLOW_NAME = "load_complaints"
SOURCE = "NHTSA_COMPLAINTS"
COMPLAINTS_FILE = PROCESSED_DIR / "complaints_clean.csv"
VEHICLES_FILE = PROCESSED_DIR / "vehicles_clean.csv"


def complaint_id(odi_number, vehicle_id, component):
    """A stable whole-number key for one complaint x car x component.

    The API has no per-row id (the flat files' CMPLID), so the key is the
    first 60 bits of a hash. The same inputs always give the same id, so
    loading twice updates rows instead of duplicating them.
    """
    text = f"{odi_number}|{vehicle_id}|{component or ''}"
    return int(sha256(text.encode()).hexdigest()[:15], 16)


def _without_make(make, model):
    """'AUDI A3' -> 'A3'. NHTSA repeats the make in some model names."""
    first, _, rest = model.strip().partition(" ")
    if rest and first.upper() in {make.upper(), make.upper().split("-")[0]}:
        return rest
    return None


def match_name(make, model, year, base_names, trim_keys, known_ids):
    """Return (vehicle_id, rule) for an NHTSA complaint name, or (None, None).

    Tried in order:
      1. The recall loader's rules (base_model, trim_prefix, base_prefix).
      2. A car the recall loader already created for exactly this NHTSA name
         (a car with no EPA match), so recalls and complaints stay together.
      3. The same rules after removing a repeated make: 'AUDI A3' -> 'A3'.
    A car is returned only if it is already in the database.
    """
    car_id, rule = resolve_nhtsa_name(make, model, year, base_names, trim_keys)
    if car_id in known_ids:
        return car_id, rule

    own_id = make_vehicle_id(make, model, year)
    if own_id in known_ids:
        return own_id, "nhtsa_name"

    short = _without_make(make, model)
    if short:
        car_id, rule = resolve_nhtsa_name(make, short, year, base_names, trim_keys)
        if car_id in known_ids:
            return car_id, f"{rule}_without_make"

    return None, None


def match_names(complaints, vehicles_clean, known_ids):
    """One row per NHTSA (make, model, year) in the complaints and car.

    Recall Radar's linking (src.build_db_tables.link_nhtsa_names), limited to
    cars already in the database. A name gets two rows only when the alias
    file points it to two cars (NHTSA's 'METRIS'); both cars get its
    complaints, as in the model.
    """
    return link_nhtsa_names(complaints, vehicles_clean, known_ids).sort(
        ["make", "model", "year", "vehicle_id"], nulls_last=True
    )


def build_complaint_tables(complaints, names):
    """Return (complaints rows, name-map rows, unmatched names, rows with no date)."""
    joined = complaints.join(names, on=["make", "model", "year"], how="left")

    matched = joined.filter(pl.col("vehicle_id").is_not_null())
    no_date = matched.filter(pl.col("received_date").is_null())
    matched = matched.filter(pl.col("received_date").is_not_null())

    ids = [
        complaint_id(odi, car, comp)
        for odi, car, comp in matched.select(
            "odi_number", "vehicle_id", "component"
        ).iter_rows()
    ]

    rows = (
        matched.with_columns(pl.Series("complaint_id", ids, dtype=pl.Int64))
        # Two NHTSA names can point to the same car; keep one row each.
        .unique(subset=["complaint_id"], keep="first", maintain_order=True)
        .select(
            "complaint_id",
            "odi_number",
            "vehicle_id",
            "component",
            pl.col("received_date").cast(pl.String).str.to_date(),
            "crash",
            "fire",
            "injuries",
            "deaths",
            pl.lit(None, dtype=pl.Int64).alias("miles"),  # not in the API
        )
    )

    # Same labels as the recall loader ('exact', 'cleaned_exact', 'alias').
    # The map's key is the NHTSA name, so a name the alias file points to two
    # cars keeps one row here (the first car); both cars get its complaints.
    used = (
        names.filter(pl.col("vehicle_id").is_not_null())
        .sort(["make", "model", "year", "vehicle_id"])
        .unique(subset=["make", "model", "year"], keep="first", maintain_order=True)
    )
    name_map = used.select(
        pl.lit(SOURCE).alias("source"),
        pl.col("make").alias("source_make"),
        pl.col("model").alias("source_model"),
        pl.col("year").alias("model_year"),
        "vehicle_id",
        pl.struct("rule", "alias")
        .map_elements(lambda r: _match_method(r["rule"], r["alias"]), return_dtype=pl.String)
        .alias("match_method"),
        pl.struct("rule", "alias")
        .map_elements(lambda r: _confidence(r["rule"], r["alias"]), return_dtype=pl.Float64)
        .alias("confidence"),
    )

    unmatched = (
        joined.filter(pl.col("vehicle_id").is_null())
        .group_by("make", "model", "year")
        .agg(pl.len().alias("complaint_rows"))
        .sort(["make", "model", "year"])
    )
    return rows, name_map, unmatched, no_date


def load_complaints(conn, complaints, vehicles_clean, dry_run=False):
    """Match, then write everything in one transaction. Returns counts."""
    known_ids = {
        r[0] for r in conn.execute("SELECT vehicle_id FROM autoatlas.vehicles")
    }
    if not known_ids:
        raise SystemExit("autoatlas.vehicles is empty. Run `make load` first.")

    names = match_names(complaints, vehicles_clean, known_ids)
    rows, name_map, unmatched, no_date = build_complaint_tables(complaints, names)

    counts = {
        "complaint_rows": rows.height,
        "complaints_odi": rows["odi_number"].n_unique(),
        "cars_with_complaints": rows["vehicle_id"].n_unique(),
        "names_matched": name_map.height,
        "names_unmatched": unmatched.height,
        "rows_unmatched": int(unmatched["complaint_rows"].sum() or 0),
        "rows_no_date": no_date.height,
    }
    if dry_run:
        return counts, unmatched

    run_id = conn.execute(
        "INSERT INTO autoatlas.pipeline_runs (flow_name, status) "
        "VALUES (%s, 'running') RETURNING run_id",
        (FLOW_NAME,),
    ).fetchone()[0]

    try:
        with conn.transaction(), conn.cursor() as cur:
            upsert(cur, "complaints", rows, ["complaint_id"])
            upsert(
                cur,
                "vehicle_name_map",
                name_map,
                ["source", "source_make", "source_model", "model_year"],
            )
            for make, model, year, n in unmatched.iter_rows():
                record = {
                    "source_make": make,
                    "source_model": model,
                    "model_year": year,
                    "complaint_rows": n,
                }
                cur.execute(
                    "INSERT INTO autoatlas.quarantine_rows "
                    "(run_id, source, reason, raw_record) VALUES (%s, %s, %s, %s)",
                    (run_id, SOURCE, "no_matching_vehicle", json.dumps(record)),
                )
            for row in no_date.drop("vehicle_id", "rule").iter_rows(named=True):
                cur.execute(
                    "INSERT INTO autoatlas.quarantine_rows "
                    "(run_id, source, reason, raw_record) VALUES (%s, %s, %s, %s)",
                    (run_id, SOURCE, "missing_received_date", json.dumps(row, default=str)),
                )
    except Exception:
        conn.execute(
            "UPDATE autoatlas.pipeline_runs "
            "SET status = 'failed', finished_at = now() WHERE run_id = %s",
            (run_id,),
        )
        raise

    conn.execute(
        "UPDATE autoatlas.pipeline_runs SET status = 'success', finished_at = now(), "
        "rows_loaded = %s, rows_rejected = %s WHERE run_id = %s",
        (rows.height, counts["rows_unmatched"] + no_date.height, run_id),
    )
    return counts, unmatched


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Match names and print the counts without writing anything",
    )
    args = parser.parse_args()

    complaints = pl.read_csv(COMPLAINTS_FILE, try_parse_dates=True)
    vehicles_clean = pl.read_csv(VEHICLES_FILE)

    with connect() as conn:
        counts, unmatched = load_complaints(
            conn, complaints, vehicles_clean, dry_run=args.dry_run
        )

    title = "DRY RUN (nothing written)" if args.dry_run else "COMPLAINTS LOAD COMPLETE"
    print(f"\n{title}")
    for name, n in counts.items():
        print(f"  {name:<22} {n:>8,}")
    if unmatched.height:
        print("\nNHTSA names with no matching car (most complaints first):")
        print(unmatched.sort("complaint_rows", descending=True).head(15))


if __name__ == "__main__":
    main()
