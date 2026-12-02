"""Every query the dashboard runs. Each returns a pandas DataFrame (or a dict).

Two layers:
- load_*(conn, ...) run one query on an open psycopg connection. They have no
  Streamlit in them, so tests/test_dashboard.py runs them on the test database.
- The functions without the prefix (regions(), comparison(), ...) are what the
  pages call: they open a connection from DATABASE_URL and are cached with
  st.cache_data, so changing a widget does not hit the database again.

Data rule 1 (docs/dashboard_plan.md): everything comes from PostgreSQL except
the Recall Radar outputs in data/ml/ (and its metrics.json), which are read as
files. The files are used only when they come from the same scoring run as the
database's latest scores (check_scoring_run); otherwise every page treats them
as missing, so a tier from one run is never explained with another run's
reasons or track record.

If the database can't be reached, DatabaseUnavailable is raised (never cached),
and the page shows "Can't reach the database right now" instead of old data.
"""

import json
import os
from decimal import Decimal
from pathlib import Path

import pandas as pd
import psycopg
import streamlit as st

from src.ml.score import TIERS_SQL

ROOT = Path(__file__).resolve().parents[1]
# The Recall Radar files. AUTOATLAS_ML_DIR points the dashboard at the folder
# the pipeline wrote (in Docker: the volume shared with the pipeline service).
ML_DIR = Path(os.environ.get("AUTOATLAS_ML_DIR") or ROOT / "data" / "ml")
MODEL_DIR = Path(os.environ.get("AUTOATLAS_MODEL_DIR") or ROOT / "models" / "recall_radar")
CACHE_TTL_SECONDS = 600


class DatabaseUnavailable(RuntimeError):
    """The database could not be reached or answered with an error."""


class ScoringRunMismatch(FileNotFoundError):
    """The Recall Radar files come from a different scoring run than the
    database's latest scores. A FileNotFoundError, so every page treats it
    like missing files and never mixes the two runs."""


REASONS_UNAVAILABLE = "Reasons aren't available for this scoring run."

# The database's latest scoring run: newest date, then the version written
# last. load_outlook_tiers shows this run, and the files must match it.
LATEST_RUN_SQL = """
    SELECT as_of_date, model_version
    FROM   autoatlas.recall_risk_scores
    ORDER  BY as_of_date DESC, created_at DESC, model_version DESC
    LIMIT  1
"""


def connect(database_url=None):
    url = database_url or os.environ.get("DATABASE_URL")
    if not url:
        raise DatabaseUnavailable("DATABASE_URL is not set")
    try:
        return psycopg.connect(url, connect_timeout=5)
    except psycopg.OperationalError as exc:
        raise DatabaseUnavailable(str(exc)) from exc


def database_reachable(database_url=None):
    """True if the database answers right now. Never cached: the pages call it
    on every run before any cached query, so when the database goes down they
    show the error instead of the cached (old) numbers."""
    try:
        with connect(database_url) as conn:
            conn.execute("SELECT 1")
        return True
    except (DatabaseUnavailable, psycopg.OperationalError):
        return False


def _frame(conn, sql, params=None):
    """Run a query and return a DataFrame; NUMERIC columns become floats."""
    with conn.cursor() as cur:
        cur.execute(sql, params)
        columns = [c.name for c in cur.description]
        rows = cur.fetchall()
    df = pd.DataFrame(rows, columns=columns)
    for col in df.columns:
        if df[col].map(lambda v: isinstance(v, Decimal)).any():
            df[col] = pd.to_numeric(df[col].map(lambda v: float(v) if v is not None else None))
    return df


# --- queries on an open connection ------------------------------------------
def load_regions(conn):
    """EIA regions with prices; the U.S. average (NUS) first."""
    return _frame(
        conn,
        """
        SELECT region_code, region_name
        FROM   (SELECT DISTINCT region_code, region_name FROM autoatlas.gas_prices) r
        ORDER  BY (region_code <> 'NUS'), region_name
        """,
    )


def load_vehicles(conn):
    return _frame(
        conn,
        """
        SELECT vehicle_id, make, model, model_year, vehicle_class, in_epa, in_nhtsa
        FROM   autoatlas.vehicles
        ORDER  BY make, model, model_year
        """,
    )


def load_comparison(conn, vehicle_ids, region, miles):
    """One row per car, in the order given (compare_vehicles)."""
    return _frame(
        conn,
        "SELECT * FROM autoatlas.compare_vehicles(%s::text[], %s, %s)",
        (list(vehicle_ids), region, int(miles)),
    )


def load_explore(conn, region, miles):
    """Every car, as compare_vehicles sees it, plus what Explore filters on:
    body class, and whether any trim is a hybrid or uses premium fuel (EPA)."""
    return _frame(
        conn,
        """
        WITH flags AS (
            SELECT vehicle_id,
                   bool_or(powertrain = 'Hybrid')         AS has_hybrid,
                   bool_or(fuel_type = 'Premium Gasoline') AS has_premium
            FROM   autoatlas.fuel_cost_by_variant(%s, %s)
            GROUP  BY vehicle_id
        )
        SELECT c.*, v.vehicle_class,
               coalesce(f.has_hybrid, FALSE)  AS has_hybrid,
               coalesce(f.has_premium, FALSE) AS has_premium
        FROM   autoatlas.compare_vehicles(
                   ARRAY(SELECT vehicle_id FROM autoatlas.vehicles), %s, %s) c
        JOIN   autoatlas.vehicles v ON v.vehicle_id = c.vehicle_id
        LEFT   JOIN flags f ON f.vehicle_id = c.vehicle_id
        ORDER  BY c.make, c.model, c.model_year
        """,
        (region, int(miles), region, int(miles)),
    )


def load_trims(conn, vehicle_ids, region, miles):
    """Every EPA configuration of the given cars, with its estimated cost."""
    return _frame(
        conn,
        """
        SELECT f.*
        FROM   autoatlas.fuel_cost_by_variant(%s, %s) f
        WHERE  f.vehicle_id = ANY (%s::text[])
        ORDER  BY f.vehicle_id, f.annual_fuel_cost NULLS LAST, f.epa_id
        """,
        (region, int(miles), list(vehicle_ids)),
    )


def load_outlook_tiers(conn, vehicle_ids):
    """Recall outlook tier per car from the latest scoring run, using the same
    TIERS_SQL the track record was measured with (src/ml/score.py)."""
    return _frame(
        conn,
        f"""
        WITH latest AS ({LATEST_RUN_SQL})
        SELECT t.vehicle_id, t.as_of_date, t.model_version, t.risk_level
        FROM   ({TIERS_SQL}) t
        JOIN   latest USING (as_of_date, model_version)
        WHERE  t.vehicle_id = ANY (%s::text[])
        """,
        (list(vehicle_ids),),
    )


def load_data_dates(conn, region):
    """The date each source runs to (for the context bar)."""
    row = _frame(
        conn,
        """
        SELECT (SELECT max(week_date) FROM autoatlas.gas_prices WHERE region_code = %s) AS prices_to,
               (SELECT max(report_date) FROM autoatlas.recalls)                        AS recalls_to,
               (SELECT max(received_date) FROM autoatlas.complaints)                  AS complaints_to,
               (SELECT max(as_of_date) FROM autoatlas.recall_risk_scores)             AS outlook_as_of
        """,
        (region,),
    )
    return row.iloc[0].to_dict()


def load_recall_history(conn, vehicle_id):
    """The recall timeline for one car, newest first (v_recall_history)."""
    return _frame(
        conn,
        """
        SELECT campaign_number, report_date, components, influenced_by, summary, remedy,
               campaign_units_affected   -- the campaign's total across all its models; may be empty
        FROM   autoatlas.v_recall_history
        WHERE  vehicle_id = %s
        ORDER  BY report_date DESC, campaign_number
        """,
        (vehicle_id,),
    )


def load_complaints(conn, vehicle_id):
    """One row per owner complaint for one car (v_complaints_dedup)."""
    return _frame(
        conn,
        """
        SELECT odi_number, received_date, components, crash, fire, injuries, deaths
        FROM   autoatlas.v_complaints_dedup
        WHERE  vehicle_id = %s
        ORDER  BY received_date
        """,
        (vehicle_id,),
    )


def load_complaint_summary(conn, vehicle_id):
    """Totals for one car, with complaints_data_as_of (v_complaint_summary)."""
    row = _frame(conn, "SELECT * FROM autoatlas.v_complaint_summary WHERE vehicle_id = %s", (vehicle_id,))
    return row.iloc[0].to_dict() if len(row) else {}


def load_gas_price_history(conn, region):
    """Weekly regular and premium prices for the region and the U.S. average."""
    return _frame(
        conn,
        """
        SELECT week_date, region_code, region_name, product_code, product_name, price_usd_per_gal
        FROM   autoatlas.gas_prices
        WHERE  region_code IN (%s, 'NUS') AND product_code IN ('EPMR', 'EPMP')
        ORDER  BY week_date, region_code, product_code
        """,
        (region,),
    )


def load_latest_prices(conn, region):
    """{product_code: (price, week)} for the region (v_latest_gas_price)."""
    rows = _frame(
        conn,
        "SELECT product_code, price_usd_per_gal, week_date FROM autoatlas.v_latest_gas_price WHERE region_code = %s",
        (region,),
    )
    return {r.product_code: (r.price_usd_per_gal, r.week_date) for r in rows.itertuples()}


def load_pipeline_runs(conn):
    """Every pipeline run, newest first."""
    return _frame(
        conn,
        """
        SELECT run_id, flow_name, started_at, finished_at, status, rows_loaded, rows_rejected
        FROM   autoatlas.pipeline_runs
        ORDER  BY started_at DESC, run_id DESC
        """,
    )


def load_coverage(conn):
    """Name matching (v_source_coverage) and how many cars had a recall lookup."""
    row = _frame(
        conn,
        """
        SELECT s.nhtsa_vehicles, s.nhtsa_with_epa, s.pct_nhtsa_with_epa,
               (SELECT count(*) FROM autoatlas.vehicles)                   AS vehicles,
               (SELECT count(*) FROM autoatlas.vehicles WHERE in_epa)      AS vehicles_in_epa,
               (SELECT count(*) FROM autoatlas.vehicles WHERE in_nhtsa)    AS recalls_checked
        FROM   autoatlas.v_source_coverage s
        """,
    )
    return row.iloc[0].to_dict()


def load_recall_coverage(conn):
    """What the loaded recall data covers, from the tables themselves, so About
    the data stays right whichever recall file the loader reads."""
    row = _frame(
        conn,
        """
        SELECT (SELECT count(*) FROM autoatlas.vehicles)                         AS cars,
               (SELECT count(*) FROM autoatlas.vehicles WHERE in_nhtsa)          AS cars_checked,
               (SELECT count(DISTINCT vehicle_id) FROM autoatlas.recall_vehicles) AS cars_with_recalls,
               (SELECT count(*) FROM autoatlas.recalls)                          AS campaigns,
               (SELECT min(report_date) FROM autoatlas.recalls)                  AS first_report,
               (SELECT max(report_date) FROM autoatlas.recalls)                  AS last_report
        """,
    )
    return row.iloc[0].to_dict()


# --- cached versions the pages call ------------------------------------------
def _run(loader, *args):
    # Only connection problems count as "unavailable". A broken query is a bug
    # and must fail loudly, not hide behind the "can't reach" message.
    try:
        with connect() as conn:
            return loader(conn, *args)
    except psycopg.OperationalError as exc:
        raise DatabaseUnavailable(str(exc)) from exc


@st.cache_data(ttl=CACHE_TTL_SECONDS, show_spinner=False)
def regions():
    return _run(load_regions)


@st.cache_data(ttl=CACHE_TTL_SECONDS, show_spinner=False)
def vehicles():
    return _run(load_vehicles)


@st.cache_data(ttl=CACHE_TTL_SECONDS, show_spinner=False)
def comparison(vehicle_ids: tuple, region: str, miles: int):
    return _run(load_comparison, vehicle_ids, region, miles)


@st.cache_data(ttl=CACHE_TTL_SECONDS, show_spinner=False)
def recall_history(vehicle_id: str):
    return _run(load_recall_history, vehicle_id)


@st.cache_data(ttl=CACHE_TTL_SECONDS, show_spinner=False)
def complaints(vehicle_id: str):
    return _run(load_complaints, vehicle_id)


@st.cache_data(ttl=CACHE_TTL_SECONDS, show_spinner=False)
def complaint_summary(vehicle_id: str):
    return _run(load_complaint_summary, vehicle_id)


@st.cache_data(ttl=CACHE_TTL_SECONDS, show_spinner=False)
def gas_price_history(region: str):
    return _run(load_gas_price_history, region)


@st.cache_data(ttl=CACHE_TTL_SECONDS, show_spinner=False)
def latest_prices(region: str):
    return _run(load_latest_prices, region)


# Pipeline status is short-lived on purpose: the data page must not show an
# old "success" after a run fails.
@st.cache_data(ttl=60, show_spinner=False)
def pipeline_runs():
    return _run(load_pipeline_runs)


@st.cache_data(ttl=60, show_spinner=False)
def recall_coverage():
    return _run(load_recall_coverage)


@st.cache_data(ttl=60, show_spinner=False)
def coverage():
    return _run(load_coverage)


@st.cache_data(ttl=CACHE_TTL_SECONDS, show_spinner=False)
def explore(region: str, miles: int):
    return _run(load_explore, region, miles)


@st.cache_data(ttl=CACHE_TTL_SECONDS, show_spinner=False)
def trims(vehicle_ids: tuple, region: str, miles: int):
    return _run(load_trims, vehicle_ids, region, miles)


@st.cache_data(ttl=CACHE_TTL_SECONDS, show_spinner=False)
def outlook_tiers(vehicle_ids: tuple):
    return _run(load_outlook_tiers, vehicle_ids)


@st.cache_data(ttl=CACHE_TTL_SECONDS, show_spinner=False)
def data_dates(region: str):
    return _run(load_data_dates, region)


def load_latest_scoring_run(conn):
    """{'model_version', 'as_of_date'} of the database's latest scores, or None."""
    df = _frame(conn, LATEST_RUN_SQL)
    if df.empty:
        return None
    return {"model_version": str(df.model_version.iloc[0]),
            "as_of_date": str(pd.Timestamp(df.as_of_date.iloc[0]).date())}


@st.cache_data(ttl=CACHE_TTL_SECONDS, show_spinner=False)
def latest_scoring_run():
    return _run(load_latest_scoring_run)


def files_scoring_run(ml_dir=ML_DIR, model_dir=MODEL_DIR):
    """{'model_version', 'as_of_date'} of the files in ml_dir, or None when
    there are none, they hold more than one run, or metrics.json (when present)
    names another version."""
    path = Path(ml_dir) / "recall_risk_scores.csv"
    if not path.exists():
        return None
    runs = pd.read_csv(path, usecols=["model_version", "as_of_date"]).drop_duplicates()
    if len(runs) != 1:
        return None
    run = {"model_version": str(runs.model_version.iloc[0]),
           "as_of_date": str(pd.Timestamp(runs.as_of_date.iloc[0]).date())}
    metrics = Path(model_dir) / "metrics.json"
    if metrics.exists() and json.loads(metrics.read_text()).get("model_version") != run["model_version"]:
        return None
    return run


def same_scoring_run(file_run, db_run):
    """True only when both are known and name the same version and date."""
    return file_run is not None and db_run is not None and file_run == db_run


def check_scoring_run(ml_dir=ML_DIR, model_dir=MODEL_DIR):
    """Raise ScoringRunMismatch unless the files match the database's latest
    scoring run. Raises DatabaseUnavailable if the database can't be reached."""
    file_run = files_scoring_run(ml_dir, model_dir)
    db_run = latest_scoring_run()
    if not same_scoring_run(file_run, db_run):
        raise ScoringRunMismatch(f"files {file_run} vs database {db_run}")


# --- Recall Radar files (data/ml/) -------------------------------------------
# The read_* functions only read; the functions the pages call first check that
# the files belong to the database's latest scoring run.
@st.cache_data(ttl=CACHE_TTL_SECONDS, show_spinner=False)
def read_tier_track_record(ml_dir=ML_DIR):
    return pd.read_csv(Path(ml_dir) / "tier_track_record.csv")


@st.cache_data(ttl=CACHE_TTL_SECONDS, show_spinner=False)
def read_tier_track_record_by_make(ml_dir=ML_DIR):
    return pd.read_csv(Path(ml_dir) / "tier_track_record_by_make.csv")


@st.cache_data(ttl=CACHE_TTL_SECONDS, show_spinner=False)
def read_model_metrics(model_dir=MODEL_DIR):
    path = Path(model_dir) / "metrics.json"
    if not path.exists():
        raise FileNotFoundError(path)
    return json.loads(path.read_text())


def tier_track_record():
    check_scoring_run()
    return read_tier_track_record(ML_DIR)


def tier_track_record_by_make():
    check_scoring_run()
    return read_tier_track_record_by_make(ML_DIR)


def model_metrics():
    check_scoring_run()
    return read_model_metrics(MODEL_DIR)


def score_notes():
    check_scoring_run()
    return read_score_notes(ML_DIR)


@st.cache_data(ttl=CACHE_TTL_SECONDS, show_spinner=False)
def read_score_notes(ml_dir=ML_DIR):
    """complaints_checked, the make note and top_reasons per car, from
    recall_risk_scores.csv. top_reasons is blank in files scored before it existed."""
    df = pd.read_csv(Path(ml_dir) / "recall_risk_scores.csv")
    if "top_reasons" in df.columns:
        df["top_reasons"] = df["top_reasons"].fillna("")  # "" = nothing pushed the score up
    else:
        df["top_reasons"] = None  # scored before top_reasons existed
    return df[["vehicle_id", "complaints_checked", "make_tier_status", "make_tier_note", "top_reasons"]]


def outlook_rows(tiers, by_make, record, notes, vehicles_df):
    """Join a car's database tier with its tier and make track records.

    Pure (no I/O): tiers comes from load_outlook_tiers, the rest from the
    files above and load_vehicles. One row per car in tiers.
    """
    record = record.set_index("risk_level")
    out = tiers.merge(vehicles_df[["vehicle_id", "make"]], on="vehicle_id", how="left")
    out = out.merge(
        by_make[["make", "risk_level", "make_tier_recalled", "make_tier_rows"]],
        on=["make", "risk_level"], how="left",
    )
    out = out.merge(notes[["vehicle_id", "make_tier_status", "make_tier_note"]], on="vehicle_id", how="left")
    out["tier_recalled_low"] = out["risk_level"].map(record["tier_recalled_low"])
    out["tier_recalled_high"] = out["risk_level"].map(record["tier_recalled_high"])
    out["backtest_years"] = record["backtest_years"].iloc[0]
    return out


def complaints_checked(vehicle_ids, notes, with_complaints=frozenset()):
    """{vehicle_id: bool}. A car missing from the scores file counts as not checked.

    Without the scores file (missing, or from another scoring run), only cars
    with complaints in the database (with_complaints) count as checked: a car
    with none might never have been looked up, so it is "Not checked", never 0.
    """
    if notes is None or notes.empty:
        return {vid: vid in with_complaints for vid in vehicle_ids}
    checked = dict(zip(notes["vehicle_id"], notes["complaints_checked"].astype(bool)))
    return {vid: bool(checked.get(vid, False)) for vid in vehicle_ids}


def load_cars_with_complaints(conn):
    return frozenset(_frame(conn, "SELECT DISTINCT vehicle_id FROM autoatlas.complaints").vehicle_id)


@st.cache_data(ttl=CACHE_TTL_SECONDS, show_spinner=False)
def cars_with_complaints():
    return _run(load_cars_with_complaints)
