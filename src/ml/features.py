"""Build the Recall Radar table: one row per car per quarterly cutoff date.

Usage:

    python -m src.ml.features     # writes data/ml/recall_features.parquet

The rule that keeps the model honest: every feature uses only events dated
BEFORE the row's cutoff, and the label uses only events ON OR AFTER it.

    features   events with date <  cutoff       (what was known that day)
    label      a recall with  cutoff <= date < cutoff + 12 months

A cutoff gets a label only if its 12 months ahead end on or before the data
end date; otherwise the answer isn't known yet and the label is null.
tests/test_ml_features.py checks both rules.
"""

import datetime as dt
import json
import math

import polars as pl

from src.ml.data import ML_DIR, link_report, load_inputs, months_between, sales_start, write_unmatched_names

HORIZON_MONTHS = 12

CATEGORICAL = ["make", "body_type"]
CAR_FEATURES = ["age_months", "n_variants", "is_hybrid"]
RECALL_FEATURES = [
    "recalls_total",
    "recalls_12m",
    "ever_recalled",
    "months_since_last_recall_or_launch",
]
# Complaint volume grows over time (more cars on the road, more people who
# know how to file), so raw counts mean different things in 2020 and 2025.
# The model sees volume as a rank among all cars on the same cutoff date
# (0 = fewest complaints, 1 = most), and the rest as shares. The raw counts
# stay in the table for the dashboard and the simple baselines.
COMPLAINT_FEATURES = [
    "complaints_3m_rank",
    "complaints_12m_rank",
    "complaint_trend",
    "crash_share_12m",
    "injury_share_12m",
    "any_fire_12m",
    "n_components_12m_rank",
    "top_component_share_12m",
]

# Version 2 inputs (audit, Nov 30, 2026). Three problems with the inputs above:
#   * age keeps lowering the risk forever, but the recall rate stops falling
#     after about 3 years (57% in a car's first year, about 32% from year 3),
#     and 2025 had many cars older than any car seen in training;
#   * months since the last recall matters most when it is short, so a log
#     scale fits it better than a straight line;
#   * one campaign usually covers several model years, so a recall of the
#     same model in ANOTHER year is a strong sign for this one.
AGE_CAP_MONTHS = 48            # older cars are treated as 48 months old
MODEL_RECALL_CAP_MONTHS = 60   # "no recall of this model yet" counts as 60 months
TIMING_FEATURES = [
    "log_months_since_recall_or_launch",
    "log_age_capped",
    "recalls_12m",
    "ever_recalled",
    "model_recalls_12m",
    "model_months_since_last_recall",
]

# The candidate input sets the training step compares. Each set lists its
# numeric inputs and the category columns turned into 0/1 columns.
#   v0 / v1  the first design (make and body type as columns), kept so the
#            results show what changed
#   v2       the audit's design: timing inputs only, no make or body columns,
#            which didn't carry over from one year to the next
# Each version is tried without and with complaints, which answers the
# project's question: do owner complaints help predict recalls?
FEATURE_SETS = {
    "v0_no_complaints": {"inputs": CAR_FEATURES + RECALL_FEATURES, "categorical": CATEGORICAL},
    "v1_with_complaints": {
        "inputs": CAR_FEATURES + RECALL_FEATURES + COMPLAINT_FEATURES,
        "categorical": CATEGORICAL,
    },
    "v2_timing": {"inputs": TIMING_FEATURES, "categorical": []},
    "v2_timing_with_complaints": {"inputs": TIMING_FEATURES + COMPLAINT_FEATURES, "categorical": []},
}
# Pairs that differ only by the complaint inputs: (with, without).
COMPLAINT_PAIRS = [
    ("v1_with_complaints", "v0_no_complaints"),
    ("v2_timing_with_complaints", "v2_timing"),
]

FEATURES_FILE = ML_DIR / "recall_features.parquet"
META_FILE = ML_DIR / "recall_features_meta.json"


# ---------------------------------------------------------------------------
# Dates
# ---------------------------------------------------------------------------
def add_months(day, months):
    """Same day of month, `months` later (days past month end are clamped)."""
    index = day.year * 12 + day.month - 1 + months
    year, month = divmod(index, 12)
    month += 1
    last_day = (dt.date(year + month // 12, month % 12 + 1, 1) - dt.timedelta(days=1)).day
    return dt.date(year, month, min(day.day, last_day))


def quarter_starts(first, last):
    """Jan 1, Apr 1, Jul 1 and Oct 1 dates from `first` to `last`, inclusive."""
    month = 3 * ((first.month - 1) // 3) + 1
    day = dt.date(first.year, month, 1)
    if day < first:
        day = add_months(day, 3)
    out = []
    while day <= last:
        out.append(day)
        day = add_months(day, 3)
    return out


def last_labeled_cutoff(data_end, horizon=HORIZON_MONTHS):
    """The latest quarter start whose `horizon` months ahead end by data_end."""
    starts = quarter_starts(dt.date(2000, 1, 1), add_months(data_end, -horizon))
    return starts[-1]


# ---------------------------------------------------------------------------
# Rows
# ---------------------------------------------------------------------------
def build_grid(cars, last_cutoff):
    """One row per car per quarter, from the car's sales start to last_cutoff."""
    rows = []
    for car_id, model_year in cars.select("car_id", "model_year").iter_rows():
        for cutoff in quarter_starts(sales_start(model_year), last_cutoff):
            rows.append((car_id, cutoff))
    return pl.DataFrame(rows, schema={"car_id": pl.String, "cutoff": pl.Date}, orient="row")


def scoring_grid(cars, as_of):
    """One row per car already on sale on `as_of` (for scoring today)."""
    on_sale = cars.filter(
        pl.col("model_year").map_elements(sales_start, return_dtype=pl.Date) <= as_of
    )
    return on_sale.select("car_id", pl.lit(as_of, dtype=pl.Date).alias("cutoff"))


# ---------------------------------------------------------------------------
# Feature groups
# ---------------------------------------------------------------------------
def _ago(months):
    return pl.col("cutoff").dt.offset_by(f"-{months}mo")


def car_features(grid, cars):
    return grid.join(cars, on="car_id", how="left").with_columns(
        pl.struct("model_year", "cutoff")
        .map_elements(
            lambda r: round(months_between(sales_start(r["model_year"]), r["cutoff"]), 2),
            return_dtype=pl.Float64,
        )
        .alias("age_months")
    )


def recall_features(grid, recalls, cars):
    """Recall history known on the cutoff date (report_date < cutoff)."""
    past = (
        grid.join(recalls, on="car_id", how="inner")
        .filter(pl.col("report_date") < pl.col("cutoff"))
        .group_by("car_id", "cutoff")
        .agg(
            pl.col("campaign_number").n_unique().alias("recalls_total"),
            pl.col("campaign_number")
            .filter(pl.col("report_date") >= _ago(12))
            .n_unique()
            .alias("recalls_12m"),
            pl.col("report_date").max().alias("last_recall_date"),
        )
    )
    out = grid.join(past, on=["car_id", "cutoff"], how="left").join(
        cars.select("car_id", "model_year"), on="car_id", how="left"
    )
    return out.with_columns(
        pl.col("recalls_total").fill_null(0),
        pl.col("recalls_12m").fill_null(0),
        pl.col("last_recall_date").is_not_null().cast(pl.Int8).alias("ever_recalled"),
        # Months without a recall: since the last one, or since sales start.
        pl.struct("last_recall_date", "model_year", "cutoff")
        .map_elements(
            lambda r: round(
                months_between(r["last_recall_date"] or sales_start(r["model_year"]), r["cutoff"]),
                2,
            ),
            return_dtype=pl.Float64,
        )
        .alias("months_since_last_recall_or_launch"),
    ).drop("model_year")


def nameplate(car_id_col="car_id"):
    """'HONDA|CR-V|2023' -> 'HONDA|CR-V': the same model in any model year."""
    return pl.col(car_id_col).str.replace(r"\|\d{4}$", "")


def same_model_recall_features(grid, recalls):
    """Recalls of the same model in ANY model year, known on the cutoff date.

    A campaign usually covers several model years at once, so a recent recall
    of the 2024 CR-V is a sign for the 2023 CR-V too. Only campaigns reported
    before the cutoff count (report_date < cutoff), like every other feature.
    """
    past = (
        grid.with_columns(nameplate().alias("nameplate"))
        .join(
            recalls.with_columns(nameplate().alias("nameplate")).select(
                "nameplate", "campaign_number", "report_date"
            ),
            on="nameplate",
            how="inner",
        )
        .filter(pl.col("report_date") < pl.col("cutoff"))
        .group_by("car_id", "cutoff")
        .agg(
            pl.col("campaign_number")
            .filter(pl.col("report_date") >= _ago(12))
            .n_unique()
            .alias("model_recalls_12m"),
            pl.col("report_date").max().alias("model_last_recall_date"),
        )
    )
    return (
        grid.join(past, on=["car_id", "cutoff"], how="left")
        .with_columns(
            pl.col("model_recalls_12m").fill_null(0),
            (
                (pl.col("cutoff") - pl.col("model_last_recall_date")).dt.total_days() / 30.4375
            )
            .fill_null(MODEL_RECALL_CAP_MONTHS)
            .clip(0, MODEL_RECALL_CAP_MONTHS)
            .round(2)
            .alias("model_months_since_last_recall"),
        )
        .drop("model_last_recall_date")
    )


def timing_transforms(table):
    """Log scales and the age cap used by the version 2 inputs."""
    return table.with_columns(
        (pl.col("months_since_last_recall_or_launch") + 1).log().round(4)
        .alias("log_months_since_recall_or_launch"),
        (pl.col("age_months").clip(0, AGE_CAP_MONTHS) + 1).log().round(4).alias("log_age_capped"),
    )


def complaint_features(grid, complaints, components):
    """Complaint activity known on the cutoff date (received_date < cutoff)."""
    past = grid.join(complaints, on="car_id", how="inner").filter(
        pl.col("received_date") < pl.col("cutoff")
    )
    in_12m = pl.col("received_date") >= _ago(12)
    counts = past.group_by("car_id", "cutoff").agg(
        pl.len().alias("complaints_total"),
        (pl.col("received_date") >= _ago(3)).sum().alias("complaints_3m"),
        (pl.col("received_date") >= _ago(6)).sum().alias("complaints_6m"),
        in_12m.sum().alias("complaints_12m"),
        ((pl.col("received_date") >= _ago(6)) & (pl.col("received_date") < _ago(3)))
        .sum()
        .alias("complaints_prev_3m"),
        (in_12m & pl.col("crash")).sum().alias("crash_12m"),
        (in_12m & pl.col("fire")).sum().alias("fire_12m"),
        (in_12m & (pl.col("injuries") > 0)).sum().alias("injury_complaints_12m"),
        pl.col("deaths").filter(in_12m).sum().alias("deaths_12m"),
    )

    parts = (
        grid.join(components, on="car_id", how="inner")
        .filter((pl.col("received_date") < pl.col("cutoff")) & (pl.col("received_date") >= _ago(12)))
        .group_by("car_id", "cutoff", "component")
        .agg(pl.col("odi_number").n_unique().alias("n"))
        .sort(["car_id", "cutoff", "n", "component"], descending=[False, False, True, False])
        .group_by("car_id", "cutoff", maintain_order=True)
        .agg(
            pl.len().alias("n_components_12m"),
            pl.col("n").first().alias("top_component_complaints_12m"),
            pl.col("component").first().alias("top_component_12m"),
        )
    )

    zero_fill = [
        "complaints_total",
        "complaints_3m",
        "complaints_6m",
        "complaints_12m",
        "complaints_prev_3m",
        "crash_12m",
        "fire_12m",
        "injury_complaints_12m",
        "deaths_12m",
        "n_components_12m",
        "top_component_complaints_12m",
    ]
    out = (
        grid.join(counts, on=["car_id", "cutoff"], how="left")
        .join(parts, on=["car_id", "cutoff"], how="left")
        .with_columns(pl.col(c).fill_null(0).cast(pl.Int64) for c in zero_fill)
    )
    share = lambda col: (
        pl.when(pl.col("complaints_12m") > 0)
        .then(pl.col(col) / pl.col("complaints_12m"))
        .otherwise(0.0)
        .round(4)
    )
    return out.with_columns(
        share("crash_12m").alias("crash_share_12m"),
        share("injury_complaints_12m").alias("injury_share_12m"),
        (pl.col("fire_12m") > 0).cast(pl.Int8).alias("any_fire_12m"),
        # Rank among the cars on the same cutoff date: 0 = fewest, 1 = most.
        *[
            ((pl.col(c).rank("average").over("cutoff") - 1) / (pl.len().over("cutoff") - 1).clip(1))
            .round(4)
            .alias(f"{c}_rank")
            for c in ("complaints_3m", "complaints_12m", "n_components_12m")
        ],
        # Rising (> 0) or falling (< 0): last 3 months vs the 3 before.
        (
            (pl.col("complaints_3m") + 1).log() - (pl.col("complaints_prev_3m") + 1).log()
        ).round(4).alias("complaint_trend"),
        # How concentrated complaints are on one part (0 when there are none).
        pl.when(pl.col("complaints_12m") > 0)
        .then(pl.col("top_component_complaints_12m") / pl.col("complaints_12m"))
        .otherwise(0.0)
        .round(4)
        .alias("top_component_share_12m"),
    )


def add_labels(grid, recalls, data_end, horizon=HORIZON_MONTHS):
    """recall_next_12m: 1 if a recall arrives in [cutoff, cutoff + horizon).

    Null when the window isn't over by data_end (the answer isn't known yet).
    Two more labels split the same recalls by who started them (NHTSA or the
    manufacturer), for the analysis in src.ml.train. The first recall in the
    window is kept for examples in the report.
    """
    if "started_by" not in recalls.columns:
        recalls = recalls.with_columns(pl.lit("MFR").alias("started_by"))
    ahead = pl.col("cutoff").dt.offset_by(f"{horizon}mo")
    future = (
        grid.join(recalls, on="car_id", how="inner")
        .filter((pl.col("report_date") >= pl.col("cutoff")) & (pl.col("report_date") < ahead))
        .sort("report_date")
        .group_by("car_id", "cutoff")
        .agg(
            pl.col("report_date").first().alias("next_recall_date"),
            pl.col("campaign_number").first().alias("next_recall_campaign"),
            (pl.col("started_by") == "NHTSA").any().alias("_nhtsa"),
            (pl.col("started_by") == "MFR").any().alias("_mfr"),
        )
    )
    known = ahead <= pl.lit(data_end, dtype=pl.Date)
    label = lambda flag: pl.when(known).then(flag.fill_null(False).cast(pl.Int8)).otherwise(None)
    return (
        grid.join(future, on=["car_id", "cutoff"], how="left")
        .with_columns(
            label(pl.col("next_recall_date").is_not_null()).alias("recall_next_12m"),
            label(pl.col("_nhtsa")).alias("nhtsa_recall_next_12m"),
            label(pl.col("_mfr")).alias("mfr_recall_next_12m"),
        )
        .drop("_nhtsa", "_mfr")
    )


# ---------------------------------------------------------------------------
# The table
# ---------------------------------------------------------------------------
def build_features(grid, inputs, with_labels=True):
    """All feature groups (and the label) for the given car x cutoff rows."""
    cars = inputs["cars"]
    out = car_features(grid, cars)
    out = out.join(
        recall_features(grid, inputs["recalls"], cars), on=["car_id", "cutoff"], how="left"
    )
    out = out.join(
        same_model_recall_features(grid, inputs["recalls"]), on=["car_id", "cutoff"], how="left"
    )
    out = timing_transforms(out)
    out = out.join(
        complaint_features(grid, inputs["complaints"], inputs["components"]),
        on=["car_id", "cutoff"],
        how="left",
    )
    if with_labels:
        out = out.join(
            add_labels(grid, inputs["recalls"], inputs["data_end"]),
            on=["car_id", "cutoff"],
            how="left",
        )
    return out.sort(["cutoff", "car_id"])


def build_training_table(inputs):
    """Every car x quarter with a known 12-month answer."""
    grid = build_grid(inputs["cars"], last_labeled_cutoff(inputs["data_end"]))
    table = build_features(grid, inputs)
    assert table["recall_next_12m"].null_count() == 0, "every training row needs a label"
    return table


def main():
    inputs = load_inputs()
    table = build_training_table(inputs)
    FEATURES_FILE.parent.mkdir(parents=True, exist_ok=True)
    table.write_parquet(FEATURES_FILE)
    unmatched = write_unmatched_names(inputs)

    report = link_report(inputs)
    positives = table["recall_next_12m"].sum()
    by_starter = inputs["recalls"].group_by("started_by").agg(pl.col("campaign_number").n_unique())
    report["linked_campaigns_by_starter"] = dict(by_starter.iter_rows())
    report.update(rows=table.height, positive_rows=int(positives),
                  first_cutoff=str(table["cutoff"].min()), last_cutoff=str(table["cutoff"].max()))
    META_FILE.write_text(json.dumps(report, indent=2))
    print("RECALL RADAR FEATURE TABLE")
    print(f"Cars (EPA):                     {report['cars']}")
    print(f"Recall campaigns linked to cars: {report['recall_campaigns_linked']} of {report['recall_campaigns_total']}")
    print(f"Complaints linked to cars:       {report['complaints_linked']:,} of {report['complaints_total']:,}")
    print(f"Data end (both sources):         {report['data_end']}")
    print(f"Rows (car x quarter):            {table.height:,}")
    print(f"Cutoffs:                         {table['cutoff'].min()} to {table['cutoff'].max()}")
    print(f"Rows with a recall in 12 months: {positives:,} ({positives / table.height:.1%})")
    print(f"Saved:                           {FEATURES_FILE.relative_to(ML_DIR.parent.parent)}")
    print(f"Names that matched no EPA car:   {unmatched.relative_to(ML_DIR.parent.parent)}")
    if math.isclose(positives, 0):
        raise ValueError("No positive labels; check that recalls were linked to cars.")


if __name__ == "__main__":
    main()
