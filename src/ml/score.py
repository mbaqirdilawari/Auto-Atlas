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

The tiers did not work equally well for every make (for Honda they did not
separate cars at all), so each car also gets its own make's record:

    make_tier_recalled / make_tier_rows   the share of that make's cars in
    this tier that had a recall within 12 months, and the car-quarters behind
    it; make_recalled is the make's share across all tiers.
    make_tier_status / make_tier_note     in_order, partly_separated or
    not_separated, and a plain sentence to show when it is not in order.

All makes are in data/ml/tier_track_record_by_make.csv.

Complaint signals are blank (not 0) for the cars whose complaints were never
downloaded; complaints_checked says which cars those are.

Scoring stops with an error, and writes nothing, if the scores are too alike
to split into tiers (for example a broken model that gives every car the
same score would otherwise put every car in High).

The CSV also carries the complaint signals the dashboard shows as "what to
watch" (the top complaint part and whether complaints are rising). The model
score itself comes only from the features the saved model was trained on.

top_reasons ("Why this tier" on the dashboard) lists, in plain words, only the
inputs that pushed this car's score up, biggest push first, separated by
REASON_SEPARATOR. An input's push is its contribution to the model's log-odds:
coefficient x standardized value, so "up" means compared with the average car
the model was trained on. Inputs that pushed the score down, pushes under
MIN_REASON_PUSH, and the inputs in NOT_A_REASON are left out.
"""

import argparse

import joblib
import numpy as np
import polars as pl

from src.ml.data import ML_DIR, ROOT, load_inputs
from src.ml.features import build_features, scoring_grid
from src.ml.train import MODEL_FILE, SCORE_DECIMALS, TIERS, assign_tiers, encode, make_display_name

SCORES_FILE = ML_DIR / "recall_risk_scores.csv"
TRACK_RECORD_FILE = ML_DIR / "tier_track_record.csv"
MAKE_RECORD_FILE = ML_DIR / "tier_track_record_by_make.csv"
FLOW_NAME = "recall_radar_score"

# The dashboard reads scores from PostgreSQL. This query gives each stored
# score the same share_scored_higher and risk_level as the CSV: cars are
# compared only with cars scored on the same date by the same model, and
# rank() gives equal scores the same rank, like rank("min") in assign_tiers.
# (Only cars that exist in autoatlas.vehicles are stored, so if any were
# skipped the shares can differ very slightly from the CSV.)
#
# Only the latest scoring run is returned (newest as_of_date, then the
# version written last), so a database that still holds an older model
# version's rows for the same date (v2 and v2.1 both scored on 2026-11-12)
# gives one outlook per car, never two.
LATEST_RUN_SQL = """
SELECT as_of_date, model_version
FROM   autoatlas.recall_risk_scores
ORDER  BY as_of_date DESC, created_at DESC, model_version DESC
LIMIT  1
"""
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
    WHERE (as_of_date, model_version) = ({LATEST_RUN_SQL})
) ranked
"""

TRACK_RECORD_COLUMNS = {"lowest": "tier_recalled_low", "highest": "tier_recalled_high", "average": "tier_recalled_avg"}

# Tiers are only meaningful if the scores actually differ. With ties at the
# 15% line, High can hold a few more than 15% of cars; more than this means
# the scores are too alike to rank.
MAX_HIGH_SHARE = 0.20
MIN_DISTINCT_SCORES = 20

COMPLAINT_SIGNALS = [
    "complaints_3m",
    "complaints_12m",
    "complaints_12m_rank",
    "complaint_trend",
    "top_component_12m",
    "top_component_share_12m",
]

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


REASON_SEPARATOR = "; "
# Not given as reasons: the model card (Results, point 8) found that shuffling
# these two changed nothing measurable, so naming them would overstate them.
NOT_A_REASON = {"ever_recalled", "model_recalls_12m"}
# Pushes smaller than this (in log-odds) are too small to be worth a sentence.
MIN_REASON_PUSH = 0.01


def input_contributions(bundle, X):
    """Each input's push on the log-odds, per car: coefficient x standardized
    value. Needs the StandardScaler + LogisticRegression pipeline that
    src.ml.train saves; any other model is refused rather than explained wrongly."""
    steps = getattr(bundle["model"], "named_steps", {})
    scaler, logistic = steps.get("standardscaler"), steps.get("logisticregression")
    if scaler is None or logistic is None:
        raise SystemExit("top_reasons needs a StandardScaler + LogisticRegression model. Run: python -m src.ml.train")
    return (np.asarray(X, dtype=float) - scaler.mean_) / scaler.scale_ * logistic.coef_[0]


def _months(m):
    m = max(float(m), 0.0)
    if m < 1:
        return "less than a month"
    n = int(round(m))
    return f"{n} month" + ("" if n == 1 else "s")


def _times(n):
    n = int(n)
    return "once" if n == 1 else f"{n} times"


def reason_text(column, row):
    """A plain sentence for one input of one car, or None to leave it out.

    row holds the car's raw values (age_months, recalls_12m, ...), not the
    log or standardized ones the model sees.
    """
    if column == "log_age_capped":
        return f"On sale for {_months(row['age_months'])}"
    if column == "log_months_since_recall_or_launch":
        if not row["ever_recalled"]:
            return None  # same as "on sale for ..." when there was never a recall
        return f"Last recalled {_months(row['months_since_last_recall_or_launch'])} ago"
    if column == "recalls_12m":
        n = int(row["recalls_12m"])
        return f"{n} recall" + ("" if n == 1 else "s") + " in the last 12 months" if n else None
    if column == "ever_recalled":
        return "Has been recalled before" if row["ever_recalled"] else None
    if column == "model_recalls_12m":
        n = int(row["model_recalls_12m"])
        return f"This model (any model year) was recalled {_times(n)} in the last 12 months" if n else None
    if column == "model_months_since_last_recall":
        return f"This model (any model year) was last recalled {_months(row['model_months_since_last_recall'])} ago"
    return None


def top_reasons(table, contributions, columns):
    """One string per car: the inputs that pushed its score up, biggest first."""
    rows = table.to_dicts()
    out = []
    for row, pushes in zip(rows, contributions):
        reasons = []
        for i in np.argsort(-pushes, kind="stable"):
            if pushes[i] < MIN_REASON_PUSH:
                break
            if columns[i] in NOT_A_REASON:
                continue
            text = reason_text(columns[i], row)
            if text and text not in reasons:
                reasons.append(text)
        out.append(REASON_SEPARATOR.join(reasons))
    return out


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


def make_track_record(bundle):
    """One row per make and tier: the make's own record (see the module doc)."""
    by_make = bundle.get("tier_track_record_by_make")
    if by_make is None:
        raise SystemExit("The saved model has no per-make track record. Run: python -m src.ml.train")
    rows = []
    for make, e in sorted(by_make.items()):
        for tier in [name for name, _ in TIERS]:
            t = e.get(tier, {})
            rows.append({
                "make": make,
                "make_name": make_display_name(make),
                "risk_level": tier,
                "make_tier_recalled": t.get("recall_rate"),
                "make_tier_rows": t.get("rows", 0),
                "make_recalled": e["All"]["recall_rate"],
                "make_tier_status": e["status"],
                "make_tier_note": e["note"],
            })
    return pl.DataFrame(rows, schema_overrides={"make_tier_recalled": pl.Float64, "make_tier_note": pl.String})


def check_tiers_are_meaningful(scored):
    """Stop if the scores are too alike to split into High / Medium / Low."""
    high_share = (scored["risk_level"] == TIERS[0][0]).mean()
    distinct = scored["risk_score"].n_unique()
    if high_share > MAX_HIGH_SHARE or distinct < MIN_DISTINCT_SCORES:
        raise SystemExit(
            f"Scores are too alike to split into tiers ({distinct} different scores, "
            f"{high_share:.0%} of cars would be High). Nothing was saved. Check the model before scoring."
        )


def blank_unchecked_complaints(scored, checked):
    """Complaint signals become blank for cars whose complaints were never downloaded."""
    is_checked = pl.col("car_id").is_in(list(checked))
    return scored.with_columns(
        is_checked.alias("complaints_checked"),
        *[pl.when(is_checked).then(pl.col(c)).otherwise(None).alias(c) for c in COMPLAINT_SIGNALS],
    )


def score_cars(bundle, inputs, as_of=None):
    """One row per car on sale on `as_of` (default: the data end date)."""
    as_of = as_of or inputs["data_end"]
    grid = scoring_grid(inputs["cars"], as_of)
    table = build_features(grid, inputs, with_labels=False)
    X, columns = encode(table, bundle["features"], bundle["categories"])
    probabilities = bundle["model"].predict_proba(X)[:, 1]
    reasons = top_reasons(table, input_contributions(bundle, X), columns)

    scored = table.with_columns(
        pl.Series("risk_score", probabilities).round(SCORE_DECIMALS),
        pl.Series("top_reasons", reasons, dtype=pl.String),
    )
    # The same tier rule the track record was measured with (src.ml.train.assign_tiers).
    scored = assign_tiers(scored, "risk_score")
    check_tiers_are_meaningful(scored)
    scored = blank_unchecked_complaints(scored, inputs["complaints_checked"])
    record = track_record(bundle).select("risk_level", *TRACK_RECORD_COLUMNS.values())
    by_make = make_track_record(bundle).drop("make_name")
    return (
        scored.join(record, on="risk_level", how="left")
        .join(by_make, on=["make", "risk_level"], how="left")
        .with_columns(pl.lit(bundle["model_version"]).alias("model_version"))
        .select(
            pl.col("car_id").alias("vehicle_id"),
            pl.col("cutoff").alias("as_of_date"),
            "risk_level",
            *TRACK_RECORD_COLUMNS.values(),
            "make_tier_recalled",
            "make_tier_rows",
            "make_recalled",
            "make_tier_status",
            "make_tier_note",
            "share_scored_higher",
            "risk_score",
            "model_version",
            "complaints_checked",
            *SIGNALS,
            "top_reasons",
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
    make_track_record(bundle).write_csv(MAKE_RECORD_FILE)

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
    notes = scores.filter(pl.col("make_tier_note").is_not_null()).select("make_tier_note").unique()
    if notes.height:
        print("\nMakes where the tiers were not in order (shown on the dashboard):")
        for (note,) in notes.sort("make_tier_note").iter_rows():
            print(f"  {note}")
    unchecked = scores.filter(~pl.col("complaints_checked")).height
    print(f"\nComplaints never downloaded for {unchecked} cars: their complaint signals are left blank.")
    print(f"\nSaved:          {SCORES_FILE.relative_to(ROOT)}")
    print(f"                {TRACK_RECORD_FILE.relative_to(ROOT)}")
    print(f"                {MAKE_RECORD_FILE.relative_to(ROOT)}")
    print("\nFirst five High-tier cars:")
    print(scores.head(5).select("vehicle_id", "risk_level", "risk_score", "recalls_12m", "top_component_12m"))

    if args.to_db:
        written, skipped = write_to_db(scores)
        print(f"\nSaved {written} scores to autoatlas.recall_risk_scores ({skipped} cars not in the database)")


if __name__ == "__main__":
    main()
