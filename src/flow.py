"""Run the AutoAtlas pipeline as a Prefect flow.

Usage (DATABASE_URL must point at the database, as for src.load_postgres):

    python -m src.flow                    # local: check and load the existing files
    python -m src.flow --mode weekly      # newest gas prices, then check and load
    python -m src.flow --mode full        # download and clean everything, then load
    python -m src.flow --with-ml          # also run the Recall Radar steps
    python -m src.flow --serve            # stay running, weekly run every Tuesday

What the flow adds on top of running the scripts by hand:

    order      Steps always run in the right order (src/flow_steps.py),
               and the flow stops at the first step that fails, so a broken
               file is never loaded.
    retries    Steps that call a government website are tried again
               automatically, up to 3 times, one minute apart.
    checks     After a step that writes to autoatlas.pipeline_runs, the flow
               reads that row back and stops if the status is not 'success'.
    run log    The flow records itself in autoatlas.pipeline_runs as
               'prefect_flow', so every run (and whether it failed) is kept.
    schedule   --serve keeps the flow running and starts the weekly mode
               every Tuesday, after EIA publishes the new gas prices.

The flow never runs sql/00_reset.sql, which deletes all data.
"""

import argparse
import importlib.util
import os
import shutil
import subprocess
import sys

import psycopg
from prefect import flow, get_run_logger, task

from src.flow_steps import (
    MODES,
    PROCESSED_DIR,
    PROJECT_ROOT,
    RETRY_DELAY_SECONDS,
    plan_steps,
)
from src.load_postgres import init_schema

FLOW_NAME = "prefect_flow"

# Every Tuesday at 22:00 UTC (5 pm in North Carolina, 3 am Wednesday in
# Pakistan). EIA surveys prices on Monday and publishes them on Monday
# evening or Tuesday, so the new week is always out by then.
WEEKLY_CRON = "0 22 * * 2"


def database_url():
    url = os.environ.get("DATABASE_URL")
    if not url:
        raise RuntimeError(
            "Set DATABASE_URL first, e.g. "
            "postgresql://postgres:postgres@localhost:5432/autoatlas"
        )
    return url


# ---------------------------------------------------------------------------
# Tasks: the single units of work Prefect tracks, retries and logs.
# ---------------------------------------------------------------------------
@task
def run_module(module, args):
    """Run `python -m <module> <args>` from the project folder."""
    logger = get_run_logger()
    command = [sys.executable, "-m", module, *args]
    logger.info("Running: %s", " ".join(command[1:]))

    result = subprocess.run(
        command,
        cwd=PROJECT_ROOT,
        capture_output=True,
        text=True,
    )

    # Show the script's own messages in the Prefect logs.
    for line in result.stdout.splitlines():
        logger.info(line)

    if result.returncode != 0:
        for line in result.stderr.splitlines():
            logger.error(line)
        raise RuntimeError(f"{module} failed with exit code {result.returncode}")


@task
def keep_pilot_copy():
    """Save the pilot recall file before the expanded lookups replace it.

    The same copy that src/pipeline.py makes.
    """
    shutil.copy2(
        PROCESSED_DIR / "recalls_clean.csv",
        PROCESSED_DIR / "recalls_pilot.csv",
    )


@task
def check_ml_code_present():
    """Stop early, with a clear message, if the Recall Radar code is missing."""
    needed = ["src.load_complaints", "src.ingest_nhtsa_recalls_flat", "src.ml.train"]
    missing = []
    for module in needed:
        try:
            found = importlib.util.find_spec(module) is not None
        except ModuleNotFoundError:
            found = False
        if not found:
            missing.append(module)

    if missing:
        raise RuntimeError(
            "The Recall Radar steps are not in this branch yet "
            f"(missing: {', '.join(missing)}). Merge pull requests #5, #6 "
            "and #7, or run the flow without --with-ml."
        )


@task
def prepare_database(url):
    """Create the schema, tables and functions if they do not exist yet.

    The run log (pipeline_runs) is itself a table, so it must exist before
    the flow can write its first row. Safe to run again: nothing is deleted.
    """
    with psycopg.connect(url, autocommit=True) as conn:
        init_schema(conn)


@task
def start_run_log(url):
    """Add a 'running' row for this flow run. Returns its run_id and the
    highest run_id from before, so later checks only look at new rows."""
    with psycopg.connect(url, autocommit=True) as conn:
        previous_max = conn.execute(
            "SELECT coalesce(max(run_id), 0) FROM autoatlas.pipeline_runs"
        ).fetchone()[0]
        run_id = conn.execute(
            "INSERT INTO autoatlas.pipeline_runs (flow_name, status) "
            "VALUES (%s, 'running') RETURNING run_id",
            (FLOW_NAME,),
        ).fetchone()[0]
    return run_id, previous_max


@task
def finish_run_log(url, run_id, status, rows_loaded=0, rows_rejected=0):
    """Mark this flow run as 'success' or 'failed'."""
    with psycopg.connect(url, autocommit=True) as conn:
        conn.execute(
            "UPDATE autoatlas.pipeline_runs SET status = %s, finished_at = now(), "
            "rows_loaded = %s, rows_rejected = %s WHERE run_id = %s",
            (status, rows_loaded, rows_rejected, run_id),
        )


@task
def check_step_logged(url, logs_as, after_run_id):
    """Read the row the step wrote to pipeline_runs and confirm it succeeded."""
    logger = get_run_logger()
    with psycopg.connect(url) as conn:
        row = conn.execute(
            "SELECT run_id, status, rows_loaded, rows_rejected "
            "FROM autoatlas.pipeline_runs "
            "WHERE flow_name = %s AND run_id > %s "
            "ORDER BY run_id DESC LIMIT 1",
            (logs_as, after_run_id),
        ).fetchone()

    if row is None:
        raise RuntimeError(f"{logs_as} did not record a run in pipeline_runs")

    run_id, status, rows_loaded, rows_rejected = row
    if status != "success":
        raise RuntimeError(f"{logs_as} run {run_id} finished with status '{status}'")

    logger.info(
        "%s run %s: success, %s rows loaded, %s rows rejected",
        logs_as,
        run_id,
        rows_loaded,
        rows_rejected,
    )
    return {"rows_loaded": rows_loaded or 0, "rows_rejected": rows_rejected or 0}


@task
def count_rows(url):
    """Count the rows in the main tables, for the end-of-run summary."""
    tables = [
        "vehicles",
        "epa_variants",
        "recalls",
        "gas_prices",
        "complaints",
        "recall_risk_scores",
    ]
    counts = {}
    with psycopg.connect(url) as conn:
        for table in tables:
            counts[table] = conn.execute(
                f"SELECT count(*) FROM autoatlas.{table}"
            ).fetchone()[0]
    return counts


# ---------------------------------------------------------------------------
# The flow: runs the tasks in order.
# ---------------------------------------------------------------------------
@flow(name="autoatlas-pipeline", log_prints=True)
def autoatlas_flow(mode: str = "local", with_ml: bool = False):
    """Run every step of the plan in order, then summarise."""
    logger = get_run_logger()
    url = database_url()
    steps = plan_steps(mode, with_ml)  # raises ValueError for an unknown mode

    if with_ml:
        check_ml_code_present()

    prepare_database(url)
    run_id, previous_max = start_run_log(url)
    logger.info("Flow run %s started: mode=%s, with_ml=%s", run_id, mode, with_ml)

    rows_loaded = 0
    rows_rejected = 0
    try:
        for s in steps:
            if s["module"] is None:
                keep_pilot_copy.with_options(name=s["name"])()
                continue

            run_module.with_options(
                name=s["name"],
                retries=s["retries"],
                retry_delay_seconds=RETRY_DELAY_SECONDS,
            )(s["module"], s["args"])

            if s["logs_as"]:
                logged = check_step_logged.with_options(name=f"check-{s['name']}")(
                    url, s["logs_as"], previous_max
                )
                rows_loaded += logged["rows_loaded"]
                rows_rejected += logged["rows_rejected"]
    except Exception:
        finish_run_log(url, run_id, "failed", rows_loaded, rows_rejected)
        raise

    finish_run_log(url, run_id, "success", rows_loaded, rows_rejected)

    counts = count_rows(url)
    print("\nAUTOATLAS FLOW COMPLETE")
    for table, n in counts.items():
        print(f"  {table:<20} {n:>8,}")

    return {"run_id": run_id, "status": "success", "counts": counts}


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument(
        "--mode", choices=MODES, default="local", help="local (default), weekly or full"
    )
    parser.add_argument(
        "--with-ml",
        action="store_true",
        help="Also run complaints, recalls and Recall Radar",
    )
    parser.add_argument(
        "--serve",
        action="store_true",
        help="Stay running and do the weekly run every Tuesday",
    )
    args = parser.parse_args()

    if args.serve:
        # Keeps running until stopped with Ctrl+C. While it runs, Prefect
        # starts the weekly mode on schedule.
        autoatlas_flow.serve(
            name="weekly-gas-prices",
            cron=WEEKLY_CRON,
            parameters={"mode": "weekly", "with_ml": args.with_ml},
        )
    else:
        autoatlas_flow(mode=args.mode, with_ml=args.with_ml)


if __name__ == "__main__":
    main()
