"""Score every car as of the latest data date.

Usage:

    python -m src.ml.score           # writes data/ml/recall_risk_scores.csv
    python -m src.ml.score --to-db   # also saves the scores in PostgreSQL

Run src.ml.features and src.ml.train first. With --to-db (DATABASE_URL must
be set, as for src.load_postgres) the scores go into
autoatlas.recall_risk_scores for every car that exists in autoatlas.vehicles;
the run is logged in autoatlas.pipeline_runs as 'recall_radar_score'. It only
adds or updates score rows and never changes any other table.

Risk levels compare cars with each other on the same date:
    High    the top 15% of scores
    Medium  the next 35%
    Low     the remaining 50%

The CSV also carries the complaint signals the dashboard shows as "what to
watch" (the top complaint part and whether complaints are rising). The model
score itself comes only from the features the saved model was trained on.
"""

import argparse

import joblib
import polars as pl

from src.ml.data import ML_DIR, ROOT, load_inputs
from src.ml.features import build_features, scoring_grid
from src.ml.train import MODEL_FILE, encode

SCORES_FILE = ML_DIR / "recall_risk_scores.csv"
FLOW_NAME = "recall_radar_score"
LEVELS = (("High", 0.15), ("Medium", 0.50))  # cumulative share from the top

SIGNALS = [
    "recalls_total",
    "recalls_12m",
    "months_since_last_recall_or_launch",
    "complaints_3m",
    "complaints_12m",
    "complaints_12m_rank",
    "complaint_trend",
    "top_component_12m",
    "top_component_share_12m",
]


def score_cars(bundle, inputs, as_of=None):
    """One row per car on sale on `as_of` (default: the data end date)."""
    as_of = as_of or inputs["data_end"]
    grid = scoring_grid(inputs["cars"], as_of)
    table = build_features(grid, inputs, with_labels=False)
    X, _ = encode(table, bundle["features"], bundle["categories"])
    probabilities = bundle["model"].predict_proba(X)[:, 1]

    scored = table.with_columns(pl.Series("risk_score", probabilities).round(3))
    # Share of cars with a higher score: 0 for the riskiest car, near 1 for the safest.
    higher = (pl.col("risk_score").rank("min", descending=True) - 1) / pl.len()
    return (
        scored.with_columns(higher.round(4).alias("share_scored_higher"))
        .with_columns(
            pl.when(pl.col("share_scored_higher") < LEVELS[0][1]).then(pl.lit("High"))
            .when(pl.col("share_scored_higher") < LEVELS[1][1]).then(pl.lit("Medium"))
            .otherwise(pl.lit("Low"))
            .alias("risk_level"),
            pl.lit(bundle["model_version"]).alias("model_version"),
        )
        .select(
            pl.col("car_id").alias("vehicle_id"),
            pl.col("cutoff").alias("as_of_date"),
            "risk_score",
            "risk_level",
            "share_scored_higher",
            "model_version",
            *SIGNALS,
        )
        .sort("risk_score", descending=True)
    )


def write_to_db(scores, database_url=None):
    """Upsert the scores into autoatlas.recall_risk_scores. Returns (written, skipped)."""
    from src.load_postgres import connect, upsert  # needs psycopg only when used

    conn = connect(database_url)
    known = {row[0] for row in conn.execute("SELECT vehicle_id FROM autoatlas.vehicles").fetchall()}
    rows = scores.filter(pl.col("vehicle_id").is_in(list(known))).select(
        "vehicle_id", "as_of_date", pl.col("risk_score").cast(pl.Float64), "model_version"
    )
    skipped = scores.height - rows.height

    run_id = conn.execute(
        "INSERT INTO autoatlas.pipeline_runs (flow_name, status) VALUES (%s, 'running') RETURNING run_id",
        (FLOW_NAME,),
    ).fetchone()[0]
    try:
        with conn.transaction(), conn.cursor() as cur:
            upsert(cur, "recall_risk_scores", rows, ["vehicle_id", "as_of_date", "model_version"])
    except Exception:
        conn.execute(
            "UPDATE autoatlas.pipeline_runs SET status = 'failed', finished_at = now() WHERE run_id = %s",
            (run_id,),
        )
        raise
    conn.execute(
        "UPDATE autoatlas.pipeline_runs SET status = 'success', finished_at = now(), "
        "rows_loaded = %s, rows_rejected = %s WHERE run_id = %s",
        (rows.height, skipped, run_id),
    )
    conn.close()
    return rows.height, skipped


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--to-db", action="store_true", help="Also upsert into autoatlas.recall_risk_scores")
    args = parser.parse_args()

    bundle = joblib.load(MODEL_FILE)
    inputs = load_inputs()
    scores = score_cars(bundle, inputs)
    SCORES_FILE.parent.mkdir(parents=True, exist_ok=True)
    scores.write_csv(SCORES_FILE)

    print("RECALL RADAR SCORES")
    print(f"Model version:  {bundle['model_version']}")
    print(f"Scored as of:   {inputs['data_end']} ({scores.height} cars on sale)")
    print(scores.group_by("risk_level").len().sort("risk_level"))
    print(f"Saved:          {SCORES_FILE.relative_to(ROOT)}")
    print("\nHighest scores:")
    print(scores.head(5).select("vehicle_id", "risk_score", "risk_level", "recalls_12m", "top_component_12m"))

    if args.to_db:
        written, skipped = write_to_db(scores)
        print(f"\nSaved {written} scores to autoatlas.recall_risk_scores ({skipped} cars not in the database)")


if __name__ == "__main__":
    main()
