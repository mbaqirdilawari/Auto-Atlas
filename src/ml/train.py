"""Train and evaluate Recall Radar on a time split, then save the model.

Usage:

    python -m src.ml.features   # first: builds data/ml/recall_features.parquet
    python -m src.ml.train      # compares models, writes models/recall_radar/

How the rows are split (by cutoff date, never at random):

    tuning       check years 2021, 2022 and 2023, each model trained only on
                 cutoffs whose answers end before that year begins
    exam-train   cutoffs up to 2023-10-01   refit the chosen settings
    exam         cutoffs in 2025            report results once

Every label looks 12 months ahead, so each training period ends at least 12
months before the period it is judged on. Their answer windows never overlap.
The 2025 exam is never used to choose anything. The 2024 cutoffs are only
used for the final model that scores today's cars.

Outputs:
    models/recall_radar/recall_radar.joblib   the final model and its settings
    models/recall_radar/metrics.json          every number in the results file
    docs/recall_radar_results.md               tables written from metrics.json
    data/ml/exam_predictions.parquet           exam rows with scores (for examples)
"""

import datetime as dt
import json

import joblib
import numpy as np
import polars as pl
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.inspection import permutation_importance
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score, roc_auc_score
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from src.ml.data import ML_DIR, ROOT, load_inputs, part_group
from src.ml.features import CATEGORICAL, FEATURE_SETS, FEATURES_FILE, HORIZON_MONTHS, META_FILE, add_months

MODEL_DIR = ROOT / "models" / "recall_radar"
MODEL_FILE = MODEL_DIR / "recall_radar.joblib"
METRICS_FILE = MODEL_DIR / "metrics.json"
RESULTS_FILE = ROOT / "docs" / "recall_radar_results.md"
EXAM_FILE = ML_DIR / "exam_predictions.parquet"

LABEL = "recall_next_12m"
TOP_SHARE = 0.15  # "High risk" = the top 15% of scores
SEED = 706

# Model choice is checked on three past years (each trained only on data whose
# answers end before that year starts) and the settings with the best average
# score win. One lucky year can't decide it.
TUNING_FOLDS = [
    (dt.date(2020, 1, 1), (dt.date(2021, 1, 1), dt.date(2021, 10, 1))),
    (dt.date(2021, 1, 1), (dt.date(2022, 1, 1), dt.date(2022, 10, 1))),
    (dt.date(2022, 1, 1), (dt.date(2023, 1, 1), dt.date(2023, 10, 1))),
]
SPLITS = {
    "exam_train": (None, dt.date(2023, 10, 1)),
    "exam": (dt.date(2025, 1, 1), dt.date(2025, 10, 1)),
}

# Directions the data should only move one way, from how recalls work:
# a recent recall or launch, and more complaints, never make a recall LESS
# likely. Boosting models are held to these (+1 up, -1 down); this stops them
# from learning a reversal that happened by chance in one period.
MONOTONE = {
    "recalls_12m": 1,
    "months_since_last_recall_or_launch": -1,
    "complaints_3m_rank": 1,
    "complaints_12m_rank": 1,
    "top_component_share_12m": 1,
}


def _boosting(max_leaf_nodes, min_samples_leaf, max_iter):
    def build(columns):
        return HistGradientBoostingClassifier(
            learning_rate=0.05,
            max_iter=max_iter,
            max_leaf_nodes=max_leaf_nodes,
            min_samples_leaf=min_samples_leaf,
            l2_regularization=1.0,
            monotonic_cst=[MONOTONE.get(c, 0) for c in columns],
            random_state=SEED,
        )
    return build


def _logistic(C):
    def build(columns):
        return make_pipeline(StandardScaler(), LogisticRegression(C=C, max_iter=5000))
    return build


CANDIDATES = {
    "logistic_C0.05": _logistic(0.05),
    "logistic_C1": _logistic(1.0),
    "boosting_small": _boosting(7, 60, 150),
    "boosting_medium": _boosting(15, 40, 250),
    "boosting_large": _boosting(31, 20, 300),
}

# Simple rules a reader can check by hand. The models have to beat these.
BASELINES = {
    "baseline_most_complaints_6m": lambda d: d["complaints_6m"].to_numpy().astype(float),
    "baseline_recent_recalls": lambda d: (
        d["recalls_12m"].to_numpy() + 0.01 * d["recalls_total"].to_numpy()
    ).astype(float),
}


# ---------------------------------------------------------------------------
# Splits and encoding
# ---------------------------------------------------------------------------
def split(table, name):
    return rows_between(table, *SPLITS[name])


def rows_between(table, first, last):
    keep = pl.col(LABEL).is_not_null()
    if first:
        keep &= pl.col("cutoff") >= first
    if last:
        keep &= pl.col("cutoff") <= last
    return table.filter(keep)


def check_no_overlap(train_end, judge_start):
    """A training period's answers must end before the judged period starts."""
    assert add_months(train_end, HORIZON_MONTHS) <= judge_start, (
        f"training labels from cutoffs up to {train_end} reach past {judge_start}"
    )


def categories_of(df):
    return {col: sorted(df[col].drop_nulls().unique().to_list()) for col in CATEGORICAL}


def encode(df, features, categories):
    """Numbers as they are, categories as 0/1 columns. Returns (X, column names)."""
    columns = list(features)
    parts = [df.select(features).cast(pl.Float64).to_numpy()]
    for col in CATEGORICAL:
        for value in categories[col]:
            parts.append((df[col] == value).cast(pl.Float64).fill_null(0).to_numpy()[:, None])
            columns.append(f"{col}={value}")
    return np.hstack(parts), columns


# ---------------------------------------------------------------------------
# Metrics
# ---------------------------------------------------------------------------
def top_k_mask(scores, share=TOP_SHARE, seed=SEED):
    """True for the top `share` of scores. Ties are broken at random (seeded),
    so a rule that gives many cars the same score gets no lucky ordering."""
    n = len(scores)
    k = max(1, int(round(share * n)))
    jitter = np.random.default_rng(seed).random(n) * 1e-9
    order = np.argsort(-(scores + jitter), kind="stable")
    mask = np.zeros(n, dtype=bool)
    mask[order[:k]] = True
    return mask


def metrics(y, scores):
    y = np.asarray(y, dtype=int)
    top = top_k_mask(np.asarray(scores, dtype=float))
    base_rate = y.mean()
    precision_top = y[top].mean()
    return {
        "rows": int(len(y)),
        "base_rate": round(float(base_rate), 4),
        "average_precision": round(float(average_precision_score(y, scores)), 4),
        "roc_auc": round(float(roc_auc_score(y, scores)), 4),
        "precision_top15": round(float(precision_top), 4),
        "recall_top15": round(float(y[top].sum() / max(1, y.sum())), 4),
        "lift_top15": round(float(precision_top / base_rate), 3) if base_rate else None,
    }


def bootstrap_difference(y, groups, scores_a, scores_b, n=1000, seed=SEED):
    """95% interval for (A - B) in average precision, ROC AUC and top-15% precision.

    Resamples whole cars (each car appears in several quarters), so the
    interval isn't too narrow.
    """
    rng = np.random.default_rng(seed)
    y = np.asarray(y)
    unique = np.unique(groups)
    rows_of = {g: np.flatnonzero(groups == g) for g in unique}
    ap_diff, top_diff, auc_diff = [], [], []
    for _ in range(n):
        idx = np.concatenate([rows_of[g] for g in rng.choice(unique, size=len(unique))])
        yy = y[idx]
        if yy.min() == yy.max():
            continue
        a, b = scores_a[idx], scores_b[idx]
        ap_diff.append(average_precision_score(yy, a) - average_precision_score(yy, b))
        auc_diff.append(roc_auc_score(yy, a) - roc_auc_score(yy, b))
        top_diff.append(yy[top_k_mask(a)].mean() - yy[top_k_mask(b)].mean())
    low, high = np.percentile(ap_diff, [2.5, 97.5])
    t_low, t_high = np.percentile(top_diff, [2.5, 97.5])
    a_low, a_high = np.percentile(auc_diff, [2.5, 97.5])
    return {
        "roc_auc_diff": round(float(np.mean(auc_diff)), 4),
        "roc_auc_diff_95ci": [round(float(a_low), 4), round(float(a_high), 4)],
        "average_precision_diff": round(float(np.mean(ap_diff)), 4),
        "average_precision_diff_95ci": [round(float(low), 4), round(float(high), 4)],
        "precision_top15_diff": round(float(np.mean(top_diff)), 4),
        "precision_top15_diff_95ci": [round(float(t_low), 4), round(float(t_high), 4)],
    }


# ---------------------------------------------------------------------------
# Training
# ---------------------------------------------------------------------------
def fit(model_name, features, train, categories):
    X, columns = encode(train, features, categories)
    model = CANDIDATES[model_name](columns)
    model.fit(X, train[LABEL].to_numpy())
    return model, columns


def predict(model, df, features, categories):
    X, _ = encode(df, features, categories)
    return model.predict_proba(X)[:, 1]


def tune(table, folds=TUNING_FOLDS):
    """Average each feature set x candidate over the past check years."""
    results = []
    for set_name, features in FEATURE_SETS.items():
        for model_name in CANDIDATES:
            per_fold = []
            for train_end, (check_start, check_end) in folds:
                check_no_overlap(train_end, check_start)
                train = rows_between(table, None, train_end)
                check = rows_between(table, check_start, check_end)
                categories = categories_of(train)
                model, _ = fit(model_name, features, train, categories)
                per_fold.append(metrics(check[LABEL], predict(model, check, features, categories)))
            results.append(
                {
                    "feature_set": set_name,
                    "model": model_name,
                    "average_precision": round(float(np.mean([m["average_precision"] for m in per_fold])), 4),
                    "roc_auc": round(float(np.mean([m["roc_auc"] for m in per_fold])), 4),
                    "precision_top15": round(float(np.mean([m["precision_top15"] for m in per_fold])), 4),
                    "per_year_average_precision": [m["average_precision"] for m in per_fold],
                }
            )
    return results


def best_per_feature_set(tuning):
    best = {}
    for row in tuning:
        current = best.get(row["feature_set"])
        if current is None or row["average_precision"] > current["average_precision"]:
            best[row["feature_set"]] = row
    return best


def exam(table, chosen):
    """Refit each chosen model on data up to 2023 and judge it once on 2025."""
    check_no_overlap(SPLITS["exam_train"][1], SPLITS["exam"][0])
    train, test = split(table, "exam_train"), split(table, "exam")
    categories = categories_of(train)
    y = test[LABEL].to_numpy()
    scores, results = {}, {}

    for name, rule in BASELINES.items():
        scores[name] = rule(test)
        results[name] = metrics(y, scores[name])

    fitted = {}
    for set_name, row in chosen.items():
        features = FEATURE_SETS[set_name]
        model, columns = fit(row["model"], features, train, categories)
        key = f"{set_name}:{row['model']}"
        scores[key] = predict(model, test, features, categories)
        results[key] = metrics(y, scores[key])
        fitted[set_name] = (model, features, columns)

    return train, test, categories, scores, results, fitted


def importance(model, test, features, columns, categories, n_repeats=10):
    """How much the exam score drops when each input is shuffled."""
    X, _ = encode(test, features, categories)
    result = permutation_importance(
        model, X, test[LABEL].to_numpy(), scoring="average_precision",
        n_repeats=n_repeats, random_state=SEED,
    )
    rows = sorted(
        zip(columns, result.importances_mean, result.importances_std),
        key=lambda r: -r[1],
    )
    return [{"input": c, "drop_in_average_precision": round(float(m), 4), "std": round(float(s), 4)} for c, m, s in rows]


def complaint_signal_by_starter(table, signal="complaints_12m_rank"):
    """Does complaint volume line up with the next recall, by who starts it?

    For each year of cutoffs: ROC AUC of the complaint-volume rank against
    "a recall started by the manufacturer" and "a recall started by NHTSA"
    in the next 12 months (0.5 = no link, 1.0 = perfect). This is a
    description of the data, not a model, and it covers every labelled year.
    """
    out = []
    for year in sorted(table["cutoff"].dt.year().unique().to_list()):
        rows = table.filter((pl.col("cutoff").dt.year() == year) & pl.col(LABEL).is_not_null())
        entry = {"year": int(year), "rows": rows.height}
        for label, name in (("mfr_recall_next_12m", "manufacturer"), ("nhtsa_recall_next_12m", "nhtsa")):
            y = rows[label].to_numpy()
            entry[f"{name}_positive_rows"] = int(y.sum())
            entry[f"{name}_auc"] = (
                round(float(roc_auc_score(y, rows[signal].to_numpy())), 3) if 0 < y.sum() < len(y) else None
            )
        out.append(entry)
    return out


def part_match(table, recall_parts, min_complaints=10, n_shuffles=1000):
    """When a recall follows, is it about the part owners complained about most?

    Rows: every labelled car-quarter with at least `min_complaints` complaints
    in the past 12 months and a recall in the next 12 months. A row "matches"
    if any recall in that window involves the car's top complaint part.
    The comparison is the same rate after shuffling the top parts between
    rows, i.e. what you'd see if complaints said nothing about which part.
    """
    rows = table.filter(
        (pl.col(LABEL) == 1) & (pl.col("complaints_12m") >= min_complaints)
        & pl.col("top_component_12m").is_not_null()
    ).with_columns(
        pl.col("top_component_12m").map_elements(part_group, return_dtype=pl.String).alias("top_part")
    ).select("car_id", "cutoff", "top_part")
    if rows.height == 0:
        return None

    window = (
        rows.join(recall_parts, on="car_id")
        .filter(
            (pl.col("report_date") >= pl.col("cutoff"))
            & (pl.col("report_date") < pl.col("cutoff").dt.offset_by(f"{HORIZON_MONTHS}mo"))
        )
        .group_by("car_id", "cutoff")
        .agg(pl.col("part").unique().alias("recall_parts"))
    )
    rows = rows.join(window, on=["car_id", "cutoff"], how="inner").sort(["car_id", "cutoff"])
    tops = rows["top_part"].to_list()
    # Sorted sets, so the seeded shuffle gives the same answer on every run.
    parts = [set(sorted(p)) for p in rows["recall_parts"].to_list()]
    matched = np.array([t in p for t, p in zip(tops, parts)])

    rng = np.random.default_rng(SEED)
    shuffled = [
        np.mean([t in p for t, p in zip(rng.permutation(tops), parts)]) for _ in range(n_shuffles)
    ]
    return {
        "rows": int(len(tops)),
        "min_complaints_12m": min_complaints,
        "match_rate": round(float(matched.mean()), 4),
        "match_rate_if_parts_shuffled": round(float(np.mean(shuffled)), 4),
        "shuffled_95pct_range": [round(float(np.percentile(shuffled, 2.5)), 4), round(float(np.percentile(shuffled, 97.5)), 4)],
    }


def find_examples(test, score_col, recall_parts, n=5):
    """Exam rows rated High that were followed by a recall of the SAME part
    owners complained about most: the clearest cases for the report.

    Rated High = in the top 15% of exam scores. The recall shown is the first
    one in the next 12 months that involves the top complaint part.
    """
    k = max(1, int(round(TOP_SHARE * test.height)))
    threshold = test[score_col].sort(descending=True)[k - 1]
    candidates = test.filter(
        (pl.col(score_col) >= threshold)
        & (pl.col(LABEL) == 1)
        & (pl.col("complaints_6m") >= 10)
        & pl.col("top_component_12m").is_not_null()
    ).with_columns(
        pl.col("top_component_12m").map_elements(part_group, return_dtype=pl.String).alias("top_part")
    )
    matched = (
        candidates.join(recall_parts, on="car_id")
        .filter(
            (pl.col("part") == pl.col("top_part"))
            & (pl.col("report_date") >= pl.col("cutoff"))
            & (pl.col("report_date") < pl.col("cutoff").dt.offset_by(f"{HORIZON_MONTHS}mo"))
        )
        .sort("report_date")
        .unique(["car_id", "cutoff"], keep="first", maintain_order=True)
    )
    return (
        matched.sort(["complaint_trend", "complaints_3m"], descending=True)
        .unique("car_id", keep="first", maintain_order=True)
        .head(n)
        .select(
            "car_id", "cutoff", score_col, "complaints_3m", "complaints_prev_3m",
            "top_component_12m", "top_component_share_12m",
            pl.col("report_date").alias("matching_recall_date"),
            pl.col("campaign_number").alias("matching_recall_campaign"),
        )
    )


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------
def train_final(table, chosen_set, chosen_model):
    """Refit on every labelled row (2019-2025 cutoffs) to score today's cars."""
    labelled = table.filter(pl.col(LABEL).is_not_null())
    categories = categories_of(labelled)
    features = FEATURE_SETS[chosen_set]
    model, columns = fit(chosen_model, features, labelled, categories)
    return model, features, columns, categories, labelled["cutoff"].max()


def write_results(metrics_doc, path=RESULTS_FILE):
    """Turn metrics.json into a short markdown file for the report."""
    ex = metrics_doc["exam"]
    lines = [
        "# Recall Radar results",
        "",
        "Written by `python -m src.ml.train` from `models/recall_radar/metrics.json`. Do not edit by hand.",
        "",
        f"Question: will a car (make + model + model year) get a new recall in the next {HORIZON_MONTHS} months?",
        f"Data end: {metrics_doc['data_end']}. Exam: cutoffs in 2025 ({ex['rows']} car-quarters, "
        f"{ex['base_rate']:.0%} had a recall within 12 months).",
        "",
        "## Exam results (2025, never used to choose anything)",
        "",
        "| Method | Average precision | ROC AUC | Precision in top 15% | Recalls caught in top 15% |",
        "|---|---|---|---|---|",
    ]
    for name, m in metrics_doc["exam_results"].items():
        lines.append(
            f"| {name} | {m['average_precision']:.3f} | {m['roc_auc']:.3f} | "
            f"{m['precision_top15']:.1%} | {m['recall_top15']:.1%} |"
        )
    lines += [
        "",
        f"Random guessing would score about {ex['base_rate']:.3f} average precision and "
        f"{ex['base_rate']:.0%} precision in the top 15%.",
        "",
        "## Differences on the exam (A minus B, 95% interval by resampling cars)",
        "",
    ]
    for key, d in metrics_doc["comparisons"].items():
        lines.append(
            f"- {key}: average precision {d['average_precision_diff']:+.3f} "
            f"[{d['average_precision_diff_95ci'][0]:+.3f}, {d['average_precision_diff_95ci'][1]:+.3f}], "
            f"ROC AUC {d['roc_auc_diff']:+.3f} [{d['roc_auc_diff_95ci'][0]:+.3f}, {d['roc_auc_diff_95ci'][1]:+.3f}], "
            f"top-15% precision {d['precision_top15_diff']:+.1%} "
            f"[{d['precision_top15_diff_95ci'][0]:+.1%}, {d['precision_top15_diff_95ci'][1]:+.1%}]"
        )
    lines += [
        "",
        "## What the final model leans on (exam, permutation importance, top 10)",
        "",
        "| Input | Drop in average precision when shuffled |",
        "|---|---|",
    ]
    for row in metrics_doc["importance"][:10]:
        lines.append(f"| {row['input']} | {row['drop_in_average_precision']:.4f} |")
    lines += [
        "",
        "## Complaints and who starts the recall (all labelled years, ROC AUC of complaint rank)",
        "",
        f"Linked campaigns: {metrics_doc['links'].get('linked_campaigns_by_starter')}. "
        "0.5 means no link between complaint volume and a recall in the next 12 months.",
        "",
        "| Cutoff year | Rows | Manufacturer recall rows | AUC | NHTSA-started recall rows | AUC |",
        "|---|---|---|---|---|---|",
    ]
    for e in metrics_doc["complaint_signal_by_starter"]:
        fmt = lambda v: "n/a" if v is None else f"{v:.2f}"
        lines.append(
            f"| {e['year']} | {e['rows']} | {e['manufacturer_positive_rows']} | {fmt(e['manufacturer_auc'])} | "
            f"{e['nhtsa_positive_rows']} | {fmt(e['nhtsa_auc'])} |"
        )
    pm = metrics_doc.get("part_match")
    if pm:
        lines += [
            "",
            "## Is the recall about the part owners complained about most?",
            "",
            f"Car-quarters with at least {pm['min_complaints_12m']} complaints in the past year that were "
            f"followed by a recall within 12 months: {pm['rows']}. The recall involved the top complaint part "
            f"in **{pm['match_rate']:.0%}** of them. If complaints said nothing about the part (top parts "
            f"shuffled between cars), the rate would be about {pm['match_rate_if_parts_shuffled']:.0%} "
            f"(95% of shuffles between {pm['shuffled_95pct_range'][0]:.0%} and {pm['shuffled_95pct_range'][1]:.0%}).",
        ]
    lines += [
        "",
        "## Model choice (average over the 2021, 2022 and 2023 check years)",
        "",
        "| Feature set | Model | Average precision | ROC AUC | Per year |",
        "|---|---|---|---|---|",
    ]
    for row in metrics_doc["tuning"]:
        per_year = ", ".join(f"{v:.3f}" for v in row["per_year_average_precision"])
        lines.append(
            f"| {row['feature_set']} | {row['model']} | {row['average_precision']:.3f} | {row['roc_auc']:.3f} | {per_year} |"
        )
    lines += ["", f"Chosen for scoring: **{metrics_doc['final_model']['feature_set']} / {metrics_doc['final_model']['model']}**", ""]
    if metrics_doc["examples"]:
        lines += [
            "## Examples: rated High in the exam, then recalled for the part owners complained about",
            "",
            "| Car | Rated on | Complaints, last 3 months (3 before) | Top complaint part | Recall of that part |",
            "|---|---|---|---|---|",
        ]
        for e in metrics_doc["examples"]:
            lines.append(
                f"| {e['car_id']} | {e['cutoff']} | {e['complaints_3m']} ({e['complaints_prev_3m']}) | "
                f"{e['top_component_12m']} ({e['top_component_share_12m']:.0%}) | "
                f"{e['matching_recall_date']} ({e['matching_recall_campaign']}) |"
            )
        lines.append("")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines))


def main():
    table = pl.read_parquet(FEATURES_FILE)

    tuning = tune(table)
    chosen = best_per_feature_set(tuning)
    train, test, categories, scores, results, fitted = exam(table, chosen)

    v0_key = f"v0_no_complaints:{chosen['v0_no_complaints']['model']}"
    v1_key = f"v1_with_complaints:{chosen['v1_with_complaints']['model']}"
    groups = test["car_id"].to_numpy()
    y = test[LABEL].to_numpy()
    # The final model is chosen on the past check years, not on the exam.
    final_set = max(chosen, key=lambda s: chosen[s]["average_precision"])
    final_name = chosen[final_set]["model"]
    exam_model, exam_features, exam_columns = fitted[final_set]
    final_key = f"{final_set}:{final_name}"
    comparisons = {"v1 vs v0": bootstrap_difference(y, groups, scores[v1_key], scores[v0_key])}
    for baseline in BASELINES:
        comparisons[f"final model vs {baseline}"] = bootstrap_difference(
            y, groups, scores[final_key], scores[baseline]
        )
    importances = importance(exam_model, test, exam_features, exam_columns, categories)

    signal = complaint_signal_by_starter(table)
    inputs = load_inputs()
    parts_check = part_match(table, inputs["recall_parts"])

    exam_scored = test.with_columns(
        pl.Series("score_v0", scores[v0_key]), pl.Series("score_v1", scores[v1_key])
    )
    score_col = "score_v1" if final_set == "v1_with_complaints" else "score_v0"
    examples = find_examples(exam_scored, score_col, inputs["recall_parts"])
    exam_scored.write_parquet(EXAM_FILE)

    model, features, columns, final_categories, trained_through = train_final(table, final_set, final_name)
    meta = json.loads(META_FILE.read_text())
    version = f"{final_set.split('_')[0]}-{final_name}-data{meta['data_end'].replace('-', '')}"

    MODEL_DIR.mkdir(parents=True, exist_ok=True)
    joblib.dump(
        {
            "model": model,
            "features": features,
            "columns": columns,
            "categories": final_categories,
            "feature_set": final_set,
            "model_name": final_name,
            "model_version": version,
            "trained_through_cutoff": str(trained_through),
            "top_share": TOP_SHARE,
        },
        MODEL_FILE,
    )

    metrics_doc = {
        "model_version": version,
        "horizon_months": HORIZON_MONTHS,
        "data_end": meta["data_end"],
        "links": meta,
        "splits": {k: [str(a) if a else None, str(b)] for k, (a, b) in SPLITS.items()},
        "tuning_folds": [[str(a), [str(b), str(c)]] for a, (b, c) in TUNING_FOLDS],
        "rows": {"exam_train": train.height, "exam": test.height,
                 "final_train": table.filter(pl.col(LABEL).is_not_null()).height},
        "tuning": tuning,
        "chosen": chosen,
        "exam": results[final_key],
        "exam_results": results,
        "comparisons": comparisons,
        "importance": importances,
        "complaint_signal_by_starter": signal,
        "part_match": parts_check,
        "final_model": {"feature_set": final_set, "model": final_name, "trained_through_cutoff": str(trained_through)},
        "examples": [
            {k: (str(v) if isinstance(v, (dt.date,)) else (round(v, 4) if isinstance(v, float) else v))
             for k, v in row.items()}
            for row in examples.to_dicts()
        ],
    }
    METRICS_FILE.write_text(json.dumps(metrics_doc, indent=2))
    write_results(metrics_doc)

    print("RECALL RADAR TRAINING")
    print(f"Exam (2025 cutoffs): {test.height} rows, {y.mean():.1%} had a recall within 12 months")
    print(f"{'method':45} {'avg prec':>9} {'ROC AUC':>8} {'top-15% precision':>18}")
    for name, m in results.items():
        print(f"{name:45} {m['average_precision']:9.3f} {m['roc_auc']:8.3f} {m['precision_top15']:18.1%}")
    d = comparisons["v1 vs v0"]
    print(
        f"\nComplaints effect (v1 - v0): average precision {d['average_precision_diff']:+.3f} "
        f"(95% interval {d['average_precision_diff_95ci'][0]:+.3f} to {d['average_precision_diff_95ci'][1]:+.3f})"
    )
    print(f"Final model: {final_set} / {final_name}, version {version}")
    print(f"Saved: {MODEL_FILE.relative_to(ROOT)}, {METRICS_FILE.relative_to(ROOT)}, {RESULTS_FILE.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
