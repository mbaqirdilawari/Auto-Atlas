"""Load the cleaned CSVs into PostgreSQL.

Usage (DATABASE_URL must point at the target database):

    python -m src.load_postgres --init   # create/update schema, then load
    python -m src.load_postgres          # load only

Safe to run again and again: rows are upserted on their primary keys, so a
second run changes nothing. The whole load is one transaction, so a failure
leaves the database exactly as it was. Every run is recorded in
autoatlas.pipeline_runs, and rejected rows go to autoatlas.quarantine_rows.
"""

import argparse
import json
import os
import sys
from pathlib import Path

import psycopg

from src.build_db_tables import PROCESSED_DIR, build_all

SQL_DIR = Path(__file__).resolve().parent.parent / "sql"
FLOW_NAME = "load_postgres"

# Load order matters because of foreign keys: vehicles first.
# name -> (primary key columns, prune)
#   prune=True  : the table is a full snapshot of the CSVs, so rows that are no
#                 longer in the CSVs are deleted (e.g. after a matching fix).
#   prune=False : rows are only added or updated. Used for vehicles (other
#                 tables point at them) and gas_prices (history is kept).
TABLES = {
    "vehicles": (["vehicle_id"], False),
    "vehicle_name_map": (
        ["source", "source_make", "source_model", "model_year"],
        True,
    ),
    "epa_variants": (["epa_id"], True),
    "recalls": (["campaign_number"], False),
    "gas_prices": (["week_date", "region_code", "product_code"], False),
    "recall_vehicles": (["campaign_number", "vehicle_id", "component"], True),
}


def connect(database_url=None):
    url = database_url or os.environ.get("DATABASE_URL")
    if not url:
        sys.exit(
            "Set DATABASE_URL, e.g. postgresql://user:pass@localhost:5432/autoatlas"
        )
    return psycopg.connect(url, autocommit=True)


def init_schema(conn):
    """Run the schema and query scripts. Both are safe to re-run."""
    for name in ("01_schema.sql", "02_queries.sql"):
        conn.execute((SQL_DIR / name).read_text())


def upsert(cur, table, df, key_cols, prune=False):
    """Insert the DataFrame's rows, updating rows whose key already exists.

    Rows are bulk-copied into a temporary table first (fast), then moved
    into the real table with INSERT ... ON CONFLICT.
    """
    cols = df.columns
    col_list = ", ".join(cols)
    stage = f"stage_{table}"

    cur.execute(
        f"CREATE TEMP TABLE {stage} ON COMMIT DROP AS "
        f"SELECT {col_list} FROM autoatlas.{table} WITH NO DATA"
    )
    with cur.copy(f"COPY {stage} ({col_list}) FROM STDIN") as copy:
        for row in df.iter_rows():
            copy.write_row(row)

    updates = ", ".join(f"{c} = EXCLUDED.{c}" for c in cols if c not in key_cols)
    action = f"DO UPDATE SET {updates}" if updates else "DO NOTHING"
    cur.execute(
        f"INSERT INTO autoatlas.{table} ({col_list}) "
        f"SELECT {col_list} FROM {stage} "
        f"ON CONFLICT ({', '.join(key_cols)}) {action}"
    )

    if prune:
        same_key = " AND ".join(f"s.{c} = t.{c}" for c in key_cols)
        cur.execute(
            f"DELETE FROM autoatlas.{table} t "
            f"WHERE NOT EXISTS (SELECT 1 FROM {stage} s WHERE {same_key})"
        )
    return df.height


def load(conn, processed_dir=PROCESSED_DIR):
    """Build the tables from the CSVs and load them. Returns row counts."""
    tables, rejected, unmatched = build_all(processed_dir)

    run_id = conn.execute(
        "INSERT INTO autoatlas.pipeline_runs (flow_name, status) "
        "VALUES (%s, 'running') RETURNING run_id",
        (FLOW_NAME,),
    ).fetchone()[0]

    counts = {}
    unmatched_rows = int(unmatched["recall_rows"].sum() or 0)
    try:
        with conn.transaction(), conn.cursor() as cur:
            for name, (key_cols, prune) in TABLES.items():
                counts[name] = upsert(cur, name, tables[name], key_cols, prune)

            # Recall links were pruned above; drop campaigns left with no car.
            cur.execute(
                "DELETE FROM autoatlas.recalls r WHERE NOT EXISTS ("
                "SELECT 1 FROM autoatlas.recall_vehicles rv "
                "WHERE rv.campaign_number = r.campaign_number)"
            )

            # NHTSA names that fit no car (same rule as the complaints loader).
            for make, model, year, n in unmatched.iter_rows():
                record = {
                    "source_make": make,
                    "source_model": model,
                    "model_year": year,
                    "recall_rows": n,
                }
                cur.execute(
                    "INSERT INTO autoatlas.quarantine_rows "
                    "(run_id, source, reason, raw_record) VALUES (%s, %s, %s, %s)",
                    (run_id, "NHTSA_RECALLS", "no_matching_vehicle", json.dumps(record)),
                )

            for row in rejected.iter_rows(named=True):
                cur.execute(
                    "INSERT INTO autoatlas.quarantine_rows "
                    "(run_id, source, reason, raw_record) VALUES (%s, %s, %s, %s)",
                    (
                        run_id,
                        "EIA",
                        "unknown_region_or_grade",
                        json.dumps(row, default=str),
                    ),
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
        (sum(counts.values()), rejected.height + unmatched_rows, run_id),
    )
    counts["rejected"] = rejected.height
    counts["unmatched_recall_names"] = unmatched.height
    return counts


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument(
        "--init",
        action="store_true",
        help="Create or update the schema, views and functions before loading",
    )
    args = parser.parse_args()

    with connect() as conn:
        if args.init:
            init_schema(conn)
            print("Schema, views and functions are up to date.")

        counts = load(conn)

    print("\nAUTOATLAS DATABASE LOAD COMPLETE")
    for name, n in counts.items():
        print(f"  {name:<18} {n:>7,}")


if __name__ == "__main__":
    main()
