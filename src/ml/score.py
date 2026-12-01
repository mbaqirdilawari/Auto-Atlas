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

What to show users: the tier and its track record, not the score.
risk_score is the model's raw output. It is used only to put cars in order
(and it is what the database stores). It should not be shown as "a 67%
chance of a recall": in the 2021-2025 backtests the share of cars recalled
within 12 months moved between about 32% and 52% from year to year, so the
same score meant different things in different years. What held every year
was the order: High tiers had more recalls than Medium, and Medium more than
Low. So each car gets its tier's track record instead:

    tier_recalled_low / _high / _avg   the lowest, highest and average share
    of that tier's cars that had a recall within 12 months, across the
    backtest years (from the saved model, written by src.ml.train).

The same numbers for every tier are saved in data/ml/tier_track_record.csv.

The CSV also carries the complaint signals the dashboard shows as "what to
watch" (the top complaint part and whether complaints are rising). The model
score itself comes only from the features the saved model was trained on.
"""

import argparse

import joblib
import polars as pl

from src.ml.data import ML_DIR, ROOT, load_inputs
from src.ml.features import build_features, scoring_grid
from src.ml.train import MODEL_FILE, SCORE_DECIMALS, TIERS, assign_tiers, encode

SCORES_FILE = ML_DIR / "recall_risk_scores.csv"
TRACK_RECORD_FILE = ML_DIR / "tier_track_record.csv"
FLOW_NAME = "recall_radar_score"

# The dashboard reads scores from PostgreSQL. This query gives each stored
# score the same share_scored_higher and risk_level as the CSV: cars are
# compared only with cars scored on the same date by the same model, and
# rank() gives equal scores the same rank, like rank("min") in assign_tiers.
# (Only cars that exist in autoatlas.vehicles are stored, so if any were
# skipped the shares can differ very slightly from the CSV.)
TIERS_SQL = f"""
SELECT vehicle_id, as_of_date, model_version, risk_score,
       share_scored_higher,
       CASE WHEN share_scored_higher < {TIERS[0][1]} THEN '{TIERS[0][0]}'
            WHEN share_scored_higher < {TIERS[1][1]} THEN '{TIERS[1][0]}'
            ELSE '{TIERS[2][0]}' END AS risk_level
FROM (
    SELECT vehicle_id, as_of_date, model_version, risk_score,
           round((rank() OVER (PARTITION BY as_of_date, model_version ORDER BY risk_score DESC) - 1)::numeric
                 / count(*) OVER (PARTITION BY as_of_date, model_version), 4) AS share_scored_higher
    FROM autoatlas.recall_risk_scores
) ranked
"""

TRACK_RECORD_COLUMNS = {"lowest": "tier_recalled_low", "highest": "tier_recalled_high", "average": "tier_recalled_avg"}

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


def track_record(bundle):
    """One row per tier (plus "All cars"): the share of its cars recalled
    within 12 months in the backtest years, as saved by src.ml.train."""
    summary = bundle.get("tier_summary")
    if summary is None:
        raise SystemExit("The saved model has no tier track record. Run: python -m src.ml.train")
    years = summary["years"]
    names = [name for name, _ in TIERS] + ["All cars"]
    return pl.DataFrame(
        [
            {
                "risk_level": name,
                **{column: summary[name][key] for key, column in TRACK_RECORD_COLUMNS.items()},
                "backtest_years": f"{years[0]}-{years[-1]}",
                "in_order_every_year": summary["in_order_every_year"],
            }
            for name in names
        ]
    )


def score_cars(bundle, inputs, as_of=None):
    """One row per car on sale on `as_of` (default: the data end date)."""
    as_of = as_of or inputs["data_end"]
    grid = scoring_grid(inputs["cars"], as_of)
    table = build_features(grid, inputs, with_labels=False)
    X, _ = encode(table, bundle["features"], bundle["categories"])
    probabilities = bundle["model"].predict_proba(X)[:, 1]

    scored = table.with_columns(pl.Series("risk_score", probabilities).round(SCORE_DECIMALS))
    # The same tier rule the track record was measured with (src.ml.train.assign_tiers).
    scored = assign_tiers(scored, "risk_score")
    record = track_record(bundle).select("risk_level", *TRACK_RECORD_COLUMNS.values())
    return (
        scored.join(record, on="risk_level", how="left")
        .with_columns(pl.lit(bundle["model_version"]).alias("model_version"))
        .select(
            pl.col("car_id").alias("vehicle_id"),
            pl.col("cutoff").alias("as_of_date"),
            "risk_level",
            *TRACK_RECORD_COLUMNS.values(),
            "share_scored_higher",
            "risk_score",
            "model_version",
            *SIGNALS,
        )
        .sort(["share_scored_higher", "vehicle_id"])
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
    record = track_record(bundle)
    SCORES_FILE.parent.mkdir(parents=True, exist_ok=True)
    scores.write_csv(SCORES_FILE)
    record.write_csv(TRACK_RECORD_FILE)

    print("RECALL RADAR SCORES")
    print(f"Model version:  {bundle['model_version']}")
    print(f"Scored as of:   {inputs['data_end']} ({scores.height} cars on sale)")
    counts = dict(scores.group_by("risk_level").len().iter_rows())
    years = record["backtest_years"][0]
    print(f"\nTiers today, and what each tier meant in {years} (share of its cars recalled within 12 months):")
    for row in record.iter_rows(named=True):
        n = counts.get(row["risk_level"], scores.height if row["risk_level"] == "All cars" else 0)
        print(f"  {row['risk_level']:8} {n:4} cars   {row['tier_recalled_low']:.0%} to "
              f"{row['tier_recalled_high']:.0%} (average {row['tier_recalled_avg']:.0%})")
    print(f"\nSaved:          {SCORES_FILE.relative_to(ROOT)}")
    print(f"                {TRACK_RECORD_FILE.relative_to(ROOT)}")
    print("\nFirst five High-tier cars:")
    print(scores.head(5).select("vehicle_id", "risk_level", "risk_score", "recalls_12m", "top_component_12m"))

    if args.to_db:
        written, skipped = write_to_db(scores)
        print(f"\nSaved {written} scores to autoatlas.recall_risk_scores ({skipped} cars not in the database)")


if __name__ == "__main__":
    main()
