"""Train and evaluate Recall Radar on a time split, then save the model.

Usage:

    python -m src.ml.features   # first: builds data/ml/recall_features.parquet
    python -m src.ml.train      # compares models, writes models/recall_radar/

How the rows are split (by cutoff date, never at random):

    tuning       check years 2021, 2022 and 2023, each model trained only on
                 cutoffs whose answers end before that year begins
    backtest     every year 2021-2025 judged the same way, for the record
    exam-train   cutoffs up to 2023-10-01   refit the chosen settings
    exam         cutoffs in 2025            report results

Every label looks 12 months ahead, so each training period ends at least 12
months before the period it is judged on. Their answer windows never overlap.

Three rules protect the choice:
  * The model is chosen on the tuning years only, never on 2024 or 2025.
  * A more complex model (boosting) replaces the simpler one (logistic
    regression) only if the bootstrap 95% interval for its average-precision
    advantage on the tuning years excludes 0 (choose_model). A higher average
    alone is not enough. This rule was added on December 1, 2026, after a
    retrain in which boosting beat logistic regression by 0.002.
  * It must beat the strongest simple rule on those same years. If it
    doesn't, training stops and saves nothing.

An honest note: the 2025 results were looked at during the audit of
November 30, 2026, before version 2 was designed. Version 2 was chosen on
the tuning years alone, but 2025 isn't a completely untouched exam.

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
from src.ml.features import (
    COMPLAINT_PAIRS,
    FEATURE_SETS,
    FEATURES_FILE,
    HORIZON_MONTHS,
    META_FILE,
    add_months,
    nameplate,
)

MODEL_DIR = ROOT / "models" / "recall_radar"
MODEL_FILE = MODEL_DIR / "recall_radar.joblib"
METRICS_FILE = MODEL_DIR / "metrics.json"
RESULTS_FILE = ROOT / "docs" / "recall_radar_results.md"
EXAM_FILE = ML_DIR / "exam_predictions.parquet"

LABEL = "recall_next_12m"
TOP_SHARE = 0.15  # "High risk" = the top 15% of scores on a date
SEED = 706
# Tiers compare cars on the same date: the top 15% are High, the next 35%
# Medium, the rest Low. Training and scoring both use assign_tiers below,
# so the track record describes exactly what the dashboard shows.
TIERS = (("High", TOP_SHARE), ("Medium", 0.50), ("Low", 1.0))
# Scores are ranked after rounding to 3 decimals, the precision the database
# stores (NUMERIC(4,3)). The dashboard ranks those stored scores, so the track
# record must be measured the same way. It also keeps tiers identical across
# computers: unrounded scores can differ in the 15th decimal between a Mac
# and Linux, which is enough to split or join a tie at the 15% line.
SCORE_DECIMALS = 3

# The model version names the input design, the model and the data end date,
# e.g. 'v2.1-logistic_C1-data20261112'. When the model changes without a new
# input design (a data or matching fix), the design's revision goes up, so old
# and new scores in autoatlas.recall_risk_scores never share a version.
#   v2.1 (December 1, 2026): plug-in and electric versions no longer count
#        for the gasoline car (src.ml.data.PLUG_IN_OR_ELECTRIC_WORDS).
DESIGN_REVISIONS = {"v2": "v2.1"}


def model_version(feature_set, model_name, data_end):
    """'v2_timing', 'logistic_C1', '2026-11-12' -> 'v2.1-logistic_C1-data20261112'."""
    design = feature_set.split("_")[0]
    return f"{DESIGN_REVISIONS.get(design, design)}-{model_name}-data{str(data_end).replace('-', '')}"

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
BACKTEST_YEARS = [2021, 2022, 2023, 2024, 2025]

# Directions the data should only move one way, from how recalls work:
# a recent recall or launch, and more complaints, never make a recall LESS
# likely. Boosting models are held to these (+1 up, -1 down); this stops them
# from learning a reversal that happened by chance in one period.
MONOTONE = {
    "recalls_12m": 1,
    "months_since_last_recall_or_launch": -1,
    "log_months_since_recall_or_launch": -1,
    "model_recalls_12m": 1,
    "model_months_since_last_recall": -1,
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

# Simple rules a reader can check by hand. A model has to beat the best of
# them on the tuning years, or it isn't saved. "Newest recall or launch" is
# the strongest: the audit found it alone matched the first model in 2025.
BASELINES = {
    "baseline_newest_recall_or_launch": lambda d: -d["months_since_last_recall_or_launch"].to_numpy().astype(float),
    "baseline_recent_recalls": lambda d: (
        d["recalls_12m"].to_numpy() + 0.01 * d["recalls_total"].to_numpy()
    ).astype(float),
    "baseline_most_complaints_6m": lambda d: d["complaints_6m"].to_numpy().astype(float),
}


class ModelNotBetterThanRule(RuntimeError):
    """The best model did not beat the best simple rule on the tuning years."""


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


def backtest_window(year):
    """(train end, test start, test end) for judging one calendar year of cutoffs."""
    train_end = dt.date(year - 1, 1, 1)
    test_start, test_end = dt.date(year, 1, 1), dt.date(year, 10, 1)
    check_no_overlap(train_end, test_start)
    return train_end, test_start, test_end


def categories_of(df, columns):
    """The values each category column takes in the training rows."""
    return {col: sorted(df[col].drop_nulls().unique().to_list()) for col in columns}


def encode(df, features, categories):
    """Numbers as they are, categories as 0/1 columns. Returns (X, column names).

    A category value never seen in training (a new make) gets all zeros.
    """
    columns = list(features)
    parts = [df.select(features).cast(pl.Float64).to_numpy()]
    for col, values in categories.items():
        for value in values:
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


def per_date_top_precision(y, scores, dates, share=TOP_SHARE):
    """Share recalled among the top `share` of cars, ranked within each date
    (the way the dashboard ranks), averaged over the dates."""
    y, scores, dates = np.asarray(y), np.asarray(scores, dtype=float), np.asarray(dates)
    values = [y[dates == d][top_k_mask(scores[dates == d], share)].mean() for d in np.unique(dates)]
    return float(np.mean(values))


def metrics(y, scores, dates=None):
    y = np.asarray(y, dtype=int)
    scores = np.asarray(scores, dtype=float)
    top = top_k_mask(scores)
    base_rate = y.mean()
    precision_top = y[top].mean()
    out = {
        "rows": int(len(y)),
        "base_rate": round(float(base_rate), 4),
        "average_precision": round(float(average_precision_score(y, scores)), 4),
        "roc_auc": round(float(roc_auc_score(y, scores)), 4),
        "precision_top15": round(float(precision_top), 4),
        "recall_top15": round(float(y[top].sum() / max(1, y.sum())), 4),
        "lift_top15": round(float(precision_top / base_rate), 3) if base_rate else None,
    }
    if dates is not None:
        out["precision_top15_per_date"] = round(per_date_top_precision(y, scores, dates), 4)
    return out


def bootstrap_difference(y, groups, scores_a, scores_b, dates, n=1000, seed=SEED):
    """95% interval for (A - B) in average precision, ROC AUC and top-15% precision.

    Resamples whole groups. The groups are models in every model year (all
    CR-Vs together), because the same car appears in several quarters and
    one campaign usually covers several model years of the same model.
    Resampling single rows would make the interval far too narrow.

    Top-15% precision is ranked within each date, like the results table and
    the dashboard (per_date_top_precision).
    """
    rng = np.random.default_rng(seed)
    y, dates = np.asarray(y), np.asarray(dates)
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
        dd = dates[idx]
        top_diff.append(per_date_top_precision(yy, a, dd) - per_date_top_precision(yy, b, dd))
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


def bootstrap_mean_yearly_ap_difference(y, groups, years, scores_a, scores_b, n=1000, seed=SEED):
    """95% interval for (A - B) in the AVERAGE of each year's average precision.

    The same measure model selection uses (tune averages the three tuning
    years' average precision), so cars are compared within their own year and
    a model gets no credit for telling the years' recall rates apart. Whole
    nameplates are resampled, as in bootstrap_difference; inside each
    resample every year's average precision is computed and the years are
    averaged.
    """
    rng = np.random.default_rng(seed)
    y, years = np.asarray(y), np.asarray(years)
    unique = np.unique(groups)
    rows_of = {g: np.flatnonzero(groups == g) for g in unique}
    year_list = sorted(set(years.tolist()))
    diffs = []
    for _ in range(n):
        idx = np.concatenate([rows_of[g] for g in rng.choice(unique, size=len(unique))])
        per_year = []
        for yr in year_list:
            sel = idx[years[idx] == yr]
            yy = y[sel]
            if len(yy) == 0 or yy.min() == yy.max():
                break
            per_year.append(
                average_precision_score(yy, scores_a[sel]) - average_precision_score(yy, scores_b[sel])
            )
        else:
            diffs.append(np.mean(per_year))
    low, high = np.percentile(diffs, [2.5, 97.5])
    return {
        "average_precision_diff": round(float(np.mean(diffs)), 4),
        "average_precision_diff_95ci": [round(float(low), 4), round(float(high), 4)],
        "resamples_used": len(diffs),
    }


def groups_of(df):
    """The resampling group of each row: the model in every model year."""
    return df.select(nameplate().alias("g"))["g"].to_numpy()


# ---------------------------------------------------------------------------
# Training
# ---------------------------------------------------------------------------
def fit(model_name, set_name, train):
    """Fit one candidate on one input set. Returns (model, columns, categories)."""
    spec = FEATURE_SETS[set_name]
    categories = categories_of(train, spec["categorical"])
    X, columns = encode(train, spec["inputs"], categories)
    model = CANDIDATES[model_name](columns)
    model.fit(X, train[LABEL].to_numpy())
    return model, columns, categories


def predict(model, df, set_name, categories):
    X, _ = encode(df, FEATURE_SETS[set_name]["inputs"], categories)
    return model.predict_proba(X)[:, 1]


def _mean_of(per_fold, key):
    return round(float(np.mean([m[key] for m in per_fold])), 4)


def tune(table, folds=TUNING_FOLDS):
    """Average each input set x candidate, and each simple rule, over the tuning years.

    Returns (models, rules, held_out). held_out has every tuning-year row
    (all three check years together, "rows") and each candidate's scores on
    them ("scores", keyed "set:model"), each scored by the model trained for
    that year. choose_model compares candidates on these.
    """
    models, rules = [], []
    fold_rows = []
    held_out_scores = {}
    for train_end, (check_start, check_end) in folds:
        check_no_overlap(train_end, check_start)
        fold_rows.append((rows_between(table, None, train_end), rows_between(table, check_start, check_end)))

    for set_name in FEATURE_SETS:
        for model_name in CANDIDATES:
            per_fold, fold_scores = [], []
            for train, check in fold_rows:
                model, _, categories = fit(model_name, set_name, train)
                scores = predict(model, check, set_name, categories)
                fold_scores.append(scores)
                per_fold.append(metrics(check[LABEL], scores, check["cutoff"]))
            held_out_scores[f"{set_name}:{model_name}"] = np.concatenate(fold_scores)
            models.append(
                {
                    "feature_set": set_name,
                    "model": model_name,
                    "average_precision": _mean_of(per_fold, "average_precision"),
                    "roc_auc": _mean_of(per_fold, "roc_auc"),
                    "precision_top15_per_date": _mean_of(per_fold, "precision_top15_per_date"),
                    "per_year_average_precision": [m["average_precision"] for m in per_fold],
                }
            )

    for rule_name, rule in BASELINES.items():
        per_fold = [metrics(check[LABEL], rule(check), check["cutoff"]) for _, check in fold_rows]
        rules.append(
            {
                "rule": rule_name,
                "average_precision": _mean_of(per_fold, "average_precision"),
                "roc_auc": _mean_of(per_fold, "roc_auc"),
                "precision_top15_per_date": _mean_of(per_fold, "precision_top15_per_date"),
                "per_year_average_precision": [m["average_precision"] for m in per_fold],
            }
        )
    held_out = {
        "rows": pl.concat([check for _, check in fold_rows]),
        "fold": np.concatenate([np.full(check.height, i) for i, (_, check) in enumerate(fold_rows)]),
        "scores": held_out_scores,
    }
    return models, rules, held_out


# Model families, simplest first. A later family must clearly beat the
# choice so far (choose_model) to replace it.
FAMILIES = ["logistic", "boosting"]


def family_of(model_name):
    return model_name.split("_")[0]


def choose_model(rows, held_out):
    """Pick the model from tuning rows, preferring the simpler family.

    Within a family the highest average precision wins. A more complex
    family's best replaces the choice only if the bootstrap 95% interval for
    its advantage in the average of the three tuning years' average
    precision (bootstrap_mean_yearly_ap_difference, the measure selection
    itself uses) is above 0.

    The first version of this rule (December 1, 2026) bootstrapped average
    precision on all tuning rows pooled together. Pooling rewards telling the
    years apart, which neither selection nor the dashboard's within-date
    tiers use, so it was replaced the same day; the pooled difference is
    still recorded for the record ("pooled_rows_*").
    Returns (chosen row, list of the comparisons made).
    """
    best = {}
    for row in rows:
        fam = family_of(row["model"])
        if fam not in best or row["average_precision"] > best[fam]["average_precision"]:
            best[fam] = row
    order = [f for f in FAMILIES if f in best]
    chosen = best[order[0]]
    checks = []
    data = held_out["rows"]
    y, groups, dates = data[LABEL].to_numpy(), groups_of(data), data["cutoff"].to_numpy()
    folds = held_out["fold"]
    for fam in order[1:]:
        challenger = best[fam]
        a = f"{challenger['feature_set']}:{challenger['model']}"
        b = f"{chosen['feature_set']}:{chosen['model']}"
        sa, sb = held_out["scores"][a], held_out["scores"][b]
        yearly = bootstrap_mean_yearly_ap_difference(y, groups, folds, sa, sb)
        pooled = bootstrap_difference(y, groups, sa, sb, dates)
        replaced = bool(yearly["average_precision_diff_95ci"][0] > 0)
        checks.append({
            "challenger": a,
            "incumbent": b,
            "challenger_average_precision": challenger["average_precision"],
            "incumbent_average_precision": chosen["average_precision"],
            "average_precision_diff": yearly["average_precision_diff"],
            "average_precision_diff_95ci": yearly["average_precision_diff_95ci"],
            "pooled_rows_average_precision_diff": pooled["average_precision_diff"],
            "pooled_rows_average_precision_diff_95ci": pooled["average_precision_diff_95ci"],
            "replaced": replaced,
        })
        if replaced:
            chosen = challenger
    return chosen, checks


def best_per_feature_set(tuning, held_out):
    """choose_model within each input set."""
    out, checks = {}, {}
    for set_name in dict.fromkeys(r["feature_set"] for r in tuning):
        rows = [r for r in tuning if r["feature_set"] == set_name]
        out[set_name], checks[set_name] = choose_model(rows, held_out)
    return out, checks


def check_beats_rules(model_rows, rule_rows):
    """The chosen model must beat the best simple rule on the tuning years,
    on both average precision and ROC AUC. Returns the comparison; raises
    ModelNotBetterThanRule otherwise, so a weaker model is never saved."""
    best_model = max(model_rows, key=lambda r: r["average_precision"])
    best_rule_ap = max(rule_rows, key=lambda r: r["average_precision"])
    best_rule_auc = max(rule_rows, key=lambda r: r["roc_auc"])
    gate = {
        "model": f"{best_model['feature_set']}:{best_model['model']}",
        "model_average_precision": best_model["average_precision"],
        "model_roc_auc": best_model["roc_auc"],
        "best_rule_by_average_precision": best_rule_ap["rule"],
        "rule_average_precision": best_rule_ap["average_precision"],
        "best_rule_by_roc_auc": best_rule_auc["rule"],
        "rule_roc_auc": best_rule_auc["roc_auc"],
    }
    gate["passed"] = bool(
        best_model["average_precision"] > best_rule_ap["average_precision"]
        and best_model["roc_auc"] > best_rule_auc["roc_auc"]
    )
    if not gate["passed"]:
        raise ModelNotBetterThanRule(
            f"{gate['model']} (AP {gate['model_average_precision']}, AUC {gate['model_roc_auc']}) "
            f"does not beat the best rule (AP {gate['rule_average_precision']}, "
            f"AUC {gate['rule_roc_auc']}) on the tuning years. Nothing was saved."
        )
    return gate, best_model


def backtest(table, set_name, model_name, years=BACKTEST_YEARS):
    """Judge one design in every year, plus the simple rules, for the record.

    Not used to choose anything. Also records each tier's actual recall rate
    per year (ranked within each date, like the dashboard), so the dashboard
    can show the tiers' track record, and the model's average score next to
    the year's actual recall rate, to show whether scores can be read as
    percentages.
    """
    out = []
    for year in years:
        train_end, test_start, test_end = backtest_window(year)
        train = rows_between(table, None, train_end)
        test = rows_between(table, test_start, test_end)
        model, _, categories = fit(model_name, set_name, train)
        scores = {"model": predict(model, test, set_name, categories)}
        for rule_name, rule in BASELINES.items():
            scores[rule_name] = rule(test)
        entry = {
            "year": year,
            "rows": test.height,
            "base_rate": round(float(test[LABEL].mean()), 4),
            "average_score": round(float(np.mean(scores["model"])), 4),
            "train_rows": train.height,
            "results": {k: metrics(test[LABEL], s, test["cutoff"]) for k, s in scores.items()},
            "tiers": tier_rates(test, scores["model"]),
            "tiers_by_make": tier_counts_by_make(test, scores["model"]),
        }
        out.append(entry)
    return out


def assign_tiers(df, score_col, date_col="cutoff"):
    """Add share_scored_higher and risk_level, ranking cars within each date.

    share_scored_higher = the share of cars on that date with a higher score
    (0 for the riskiest car). Scores are compared after rounding to
    SCORE_DECIMALS; cars with equal rounded scores share a rank, so they
    always land in the same tier.
    """
    rounded = pl.col(score_col).round(SCORE_DECIMALS)
    higher = (rounded.rank("min", descending=True) - 1) / pl.len()
    level = pl.lit(TIERS[-1][0])
    for name, share in reversed(TIERS[:-1]):
        level = pl.when(pl.col("share_scored_higher") < share).then(pl.lit(name)).otherwise(level)
    return df.with_columns(higher.over(date_col).round(4).alias("share_scored_higher")).with_columns(
        level.alias("risk_level")
    )


def tier_rates(rows, scores):
    """Actual recall rate of each tier, with tiers set within each date."""
    ranked = assign_tiers(rows.with_columns(pl.Series("s", scores)), "s")
    rates = ranked.group_by("risk_level").agg(
        pl.len().alias("rows"), pl.col(LABEL).mean().round(4).alias("recall_rate")
    )
    return {t: {"rows": int(n), "recall_rate": float(r)} for t, n, r in rates.iter_rows()}


def tier_counts_by_make(rows, scores):
    """Rows and recalls per make and tier. Tiers are still set among ALL cars
    on each date, exactly as the dashboard sets them; only the counting is
    split by make."""
    ranked = assign_tiers(rows.with_columns(pl.Series("s", scores)), "s")
    counts = ranked.group_by("make", "risk_level").agg(
        pl.len().alias("rows"), pl.col(LABEL).sum().alias("recalled")
    )
    out = {}
    for make, tier, n, recalled in counts.iter_rows():
        out.setdefault(make, {})[tier] = {"rows": int(n), "recalled": int(recalled)}
    return out


# Two tiers whose recall shares are less than 5 percentage points apart count
# as "about the same" in a make's record: with a few hundred car-quarters per
# tier, smaller gaps are within the noise.
SAME_WITHIN = 0.05


def make_display_name(make):
    return make if make in ("BMW",) else make.title()


def make_tier_summary(record):
    """Each make's track record per tier, pooled over the backtest years.

    status (tiers less than SAME_WITHIN apart count as about the same):
      in_order          High clearly above Medium, Medium clearly above Low
      partly_separated  High clearly above Low, but High and Medium (or
                        Medium and Low) were about the same, or in the wrong
                        order (the note then says which was lower)
      not_separated     High not clearly above Low: the tier says nothing
                        about cars of this make
    """
    names = [name for name, _ in TIERS]
    years = [b["year"] for b in record]
    span = f"{years[0]}\u2013{years[-1]}"
    pooled = {}
    for b in record:
        for make, tiers in b["tiers_by_make"].items():
            for tier, v in tiers.items():
                p = pooled.setdefault(make, {}).setdefault(tier, {"rows": 0, "recalled": 0})
                p["rows"] += v["rows"]
                p["recalled"] += v["recalled"]

    out = {}
    for make in sorted(pooled):
        tiers = pooled[make]
        entry = {
            tier: {"rows": v["rows"], "recall_rate": round(v["recalled"] / v["rows"], 4)}
            for tier, v in tiers.items()
        }
        rows = sum(v["rows"] for v in tiers.values())
        entry["All"] = {"rows": rows, "recall_rate": round(sum(v["recalled"] for v in tiers.values()) / rows, 4)}
        high, medium, low = (entry.get(n, {}).get("recall_rate") for n in names)
        name = make_display_name(make)
        if high is None or low is None or high - low < SAME_WITHIN:
            status = "not_separated"
            note = (f"In {span}, the tiers did not separate {name} cars: "
                    f"{entry['All']['recall_rate']:.0%} of them got a recall within 12 months, whatever their tier.")
        elif medium is not None and medium - high >= SAME_WITHIN:
            status = "partly_separated"
            note = (f"In {span}, High {name} cars got recalls less often than Medium ones "
                    f"({high:.0%} against {medium:.0%}); Low ones less often still ({low:.0%}).")
        elif medium is not None and high - medium < SAME_WITHIN:
            status = "partly_separated"
            note = (f"In {span}, High and Medium {name} cars got recalls about equally often "
                    f"({high:.0%} and {medium:.0%}); Low ones less often ({low:.0%}).")
        elif medium is not None and low - medium >= SAME_WITHIN:
            status = "partly_separated"
            note = (f"In {span}, Low {name} cars got recalls more often than Medium ones "
                    f"({low:.0%} against {medium:.0%}); High ones more often still ({high:.0%}).")
        elif medium is not None and medium - low < SAME_WITHIN:
            status = "partly_separated"
            note = (f"In {span}, Medium and Low {name} cars got recalls about equally often "
                    f"({medium:.0%} and {low:.0%}); High ones more often ({high:.0%}).")
        else:
            status, note = "in_order", None
        entry.update({"status": status, "note": note})
        out[make] = entry
    return out


def tier_summary(record):
    """What each tier has meant across the backtest years: the lowest,
    highest and average share of its cars recalled within 12 months.

    This is what the dashboard shows next to a tier instead of a percentage:
    the model's probabilities drift with each year's overall recall rate,
    but the tiers' order held.
    """
    def spread(values):
        return {
            "lowest": round(min(values), 4),
            "highest": round(max(values), 4),
            "average": round(float(np.mean(values)), 4),
        }

    names = [name for name, _ in TIERS]
    out = {"years": [b["year"] for b in record]}
    for name in names:
        out[name] = spread([b["tiers"][name]["recall_rate"] for b in record])
    out["All cars"] = spread([b["base_rate"] for b in record])
    gaps = [
        (b["tiers"][hi]["recall_rate"] - b["tiers"][lo]["recall_rate"], f"{hi} vs {lo}", b["year"])
        for b in record
        for hi, lo in zip(names, names[1:])
    ]
    out["in_order_every_year"] = all(gap > 0 for gap, _, _ in gaps)
    gap, pair, year = min(gaps)
    out["closest_call"] = {"tiers": pair, "year": year, "gap": round(gap, 4)}
    return out


def exam(table, chosen):
    """Refit each set's best model on data up to 2023 and judge it on 2025."""
    check_no_overlap(SPLITS["exam_train"][1], SPLITS["exam"][0])
    train, test = split(table, "exam_train"), split(table, "exam")
    y = test[LABEL].to_numpy()
    scores, results, fitted = {}, {}, {}

    for name, rule in BASELINES.items():
        scores[name] = rule(test)
        results[name] = metrics(y, scores[name], test["cutoff"])

    for set_name, row in chosen.items():
        model, columns, categories = fit(row["model"], set_name, train)
        key = f"{set_name}:{row['model']}"
        scores[key] = predict(model, test, set_name, categories)
        results[key] = metrics(y, scores[key], test["cutoff"])
        fitted[set_name] = (model, columns, categories)

    return train, test, scores, results, fitted


def importance(model, test, set_name, columns, categories, n_repeats=10):
    """How much the exam score drops when each input is shuffled."""
    X, _ = encode(test, FEATURE_SETS[set_name]["inputs"], categories)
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

    Rated High = in the top 15% of scores on that date. The recall shown is
    the first one in the next 12 months that involves the top complaint part.
    """
    ranked = assign_tiers(test, score_col)
    candidates = ranked.filter(
        (pl.col("risk_level") == "High")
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
        matched.sort(["complaint_trend", "complaints_3m", "car_id"], descending=[True, True, False])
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
def train_final(table, set_name, model_name):
    """Refit on every labelled row (2019-2025 cutoffs) to score today's cars."""
    labelled = table.filter(pl.col(LABEL).is_not_null())
    model, columns, categories = fit(model_name, set_name, labelled)
    return model, columns, categories, labelled["cutoff"].max()


def _pct(v):
    return f"{v:.1%}"


def write_results(doc, path=RESULTS_FILE):
    """Turn metrics.json into a short markdown file for the report."""
    final = doc["final_model"]
    gate = doc["gate"]
    ex = doc["exam"]
    lines = [
        "# Recall Radar results",
        "",
        "Written by `python -m src.ml.train` from `models/recall_radar/metrics.json`. Do not edit by hand.",
        "",
        f"Question: will a car (make + model + model year) get a new recall in the next {HORIZON_MONTHS} months?",
        f"Model: **{doc['model_version']}** ({final['feature_set']} / {final['model']}). Data end: {doc['data_end']}.",
        "",
        "## Model choice (tuning years 2021, 2022 and 2023 only)",
        "",
        f"Chosen: **{gate['model']}**, average precision {gate['model_average_precision']:.3f}, "
        f"ROC AUC {gate['model_roc_auc']:.3f}. Best simple rule: {gate['best_rule_by_average_precision']} "
        f"(average precision {gate['rule_average_precision']:.3f}) and {gate['best_rule_by_roc_auc']} "
        f"(ROC AUC {gate['rule_roc_auc']:.3f}). Beats the best rule on both: **{'yes' if gate['passed'] else 'no'}**.",
        "",
    ]
    choice = doc.get("model_choice")
    if choice:
        lines += [
            "Simpler model first: " + choice["rule"] + f" (rule added {choice['rule_added']}).",
            "",
            "| Challenger | Current choice | Average precision (challenger vs current) | Advantage, per-year average (95% interval) | Pooled rows, first version (95% interval) | Replaces it? |",
            "|---|---|---|---|---|---|",
        ]
        for c in choice["checks"]:
            lo, hi = c["average_precision_diff_95ci"]
            lines.append(
                f"| {c['challenger']} | {c['incumbent']} | {c['challenger_average_precision']:.3f} vs "
                f"{c['incumbent_average_precision']:.3f} | {c['average_precision_diff']:+.3f} ({lo:+.3f} to {hi:+.3f}) | "
                f"{c['pooled_rows_average_precision_diff']:+.3f} ({c['pooled_rows_average_precision_diff_95ci'][0]:+.3f} to "
                f"{c['pooled_rows_average_precision_diff_95ci'][1]:+.3f}) | "
                f"{'yes' if c['replaced'] else 'no'} |"
            )
        lines.append("")
    lines += [
        "| Input set | Model | Average precision | ROC AUC | Top-15% precision (per date) | Per year |",
        "|---|---|---|---|---|---|",
    ]
    for row in sorted(doc["tuning"], key=lambda r: -r["average_precision"]):
        per_year = ", ".join(f"{v:.3f}" for v in row["per_year_average_precision"])
        lines.append(
            f"| {row['feature_set']} | {row['model']} | {row['average_precision']:.3f} | "
            f"{row['roc_auc']:.3f} | {_pct(row['precision_top15_per_date'])} | {per_year} |"
        )
    for row in doc["tuning_rules"]:
        per_year = ", ".join(f"{v:.3f}" for v in row["per_year_average_precision"])
        lines.append(
            f"| rule | {row['rule']} | {row['average_precision']:.3f} | {row['roc_auc']:.3f} | "
            f"{_pct(row['precision_top15_per_date'])} | {per_year} |"
        )

    lines += [
        "",
        "## Every year, judged the same way (for the record, not used to choose)",
        "",
        "Each year's model is trained only on cutoffs whose 12-month answers end before that year starts.",
        "",
        "\"Recalled\" is the share of cars that really had a recall within 12 months; "
        "\"Average score\" is what the model's scores averaged. When they differ, a score is not a "
        "trustworthy percentage, which is why the dashboard shows tiers and their track record.",
        "",
        "| Year | Rows | Recalled | Average score | Model ROC AUC | Best rule ROC AUC | Model top 15% | High | Medium | Low |",
        "|---|---|---|---|---|---|---|---|---|---|",
    ]
    for b in doc["backtest"]:
        rules = {k: v for k, v in b["results"].items() if k != "model"}
        best_rule = max(rules.values(), key=lambda m: m["roc_auc"])
        t = b["tiers"]
        lines.append(
            f"| {b['year']} | {b['rows']} | {_pct(b['base_rate'])} | {_pct(b['average_score'])} | "
            f"{b['results']['model']['roc_auc']:.3f} | "
            f"{best_rule['roc_auc']:.3f} | {_pct(b['results']['model']['precision_top15_per_date'])} | "
            f"{_pct(t['High']['recall_rate'])} | {_pct(t['Medium']['recall_rate'])} | {_pct(t['Low']['recall_rate'])} |"
        )

    ts = doc["tier_summary"]
    lines += [
        "",
        "## What each tier has meant (share of its cars recalled within 12 months, "
        f"{ts['years'][0]}\u2013{ts['years'][-1]})",
        "",
        "Shown on the dashboard instead of a percentage. Tiers in the right order every year: "
        f"**{'yes' if ts['in_order_every_year'] else 'no'}**. Closest call: {ts['closest_call']['tiers']} in "
        f"{ts['closest_call']['year']}, {ts['closest_call']['gap'] * 100:.1f} percentage points apart.",
        "",
        "| Tier | Lowest year | Highest year | Average |",
        "|---|---|---|---|",
    ]
    for name in [n for n, _ in TIERS] + ["All cars"]:
        t = ts[name]
        lines.append(f"| {name} | {_pct(t['lowest'])} | {_pct(t['highest'])} | {_pct(t['average'])} |")
    bm = doc["tier_track_record_by_make"]
    lines += [
        "",
        f"## The same tiers, by make ({ts['years'][0]}\u2013{ts['years'][-1]} pooled)",
        "",
        "Tiers are still set among all cars on each date, as on the dashboard; only the counting is split by make. "
        "Each cell is the share of that make's cars in that tier that got a recall within 12 months, with the number of "
        "car-quarters behind it. The dashboard shows a car's own make's record.",
        "",
        "| Make | High | Medium | Low | All | Tiers |",
        "|---|---|---|---|---|---|",
    ]
    order = {"in_order": "in order", "partly_separated": "partly separated", "not_separated": "**not separated**"}
    for make, e in sorted(bm.items(), key=lambda kv: -(kv[1].get("High", {}).get("recall_rate") or 0)):
        cells = [
            f"{_pct(e[t]['recall_rate'])} ({e[t]['rows']})" if t in e else "n/a"
            for t in [n for n, _ in TIERS] + ["All"]
        ]
        lines.append(f"| {make_display_name(make)} | " + " | ".join(cells) + f" | {order[e['status']]} |")
    notes = [e["note"] for _, e in sorted(bm.items()) if e["note"]]
    if notes:
        lines += [""] + [f"- {n}" for n in notes]
    lines += [
        "",
        f"## 2025 exam ({ex['rows']} car-quarters, {ex['base_rate']:.0%} had a recall within 12 months)",
        "",
        "Looked at during the November 30, 2026 audit, before version 2 was designed; version 2 was chosen on the tuning years only.",
        "",
        "| Method | Average precision | ROC AUC | Top-15% precision (per date) |",
        "|---|---|---|---|",
    ]
    for name, m in sorted(doc["exam_results"].items(), key=lambda kv: -kv[1]["roc_auc"]):
        lines.append(
            f"| {name} | {m['average_precision']:.3f} | {m['roc_auc']:.3f} | {_pct(m['precision_top15_per_date'])} |"
        )
    lines += [
        "",
        "## Differences on the exam (A minus B, 95% interval resampling whole models across years)",
        "",
    ]
    for key, d in doc["comparisons"].items():
        lines.append(
            f"- {key}: ROC AUC {d['roc_auc_diff']:+.3f} [{d['roc_auc_diff_95ci'][0]:+.3f}, {d['roc_auc_diff_95ci'][1]:+.3f}], "
            f"average precision {d['average_precision_diff']:+.3f} "
            f"[{d['average_precision_diff_95ci'][0]:+.3f}, {d['average_precision_diff_95ci'][1]:+.3f}], "
            f"top-15% precision {d['precision_top15_diff']:+.1%} "
            f"[{d['precision_top15_diff_95ci'][0]:+.1%}, {d['precision_top15_diff_95ci'][1]:+.1%}]"
        )
    lines += [
        "",
        "## What the final model leans on (exam, permutation importance)",
        "",
        "| Input | Drop in average precision when shuffled |",
        "|---|---|",
    ]
    for row in doc["importance"][:10]:
        lines.append(f"| {row['input']} | {row['drop_in_average_precision']:.4f} |")

    lines += [
        "",
        "## Complaints and who starts the recall (all labelled years, ROC AUC of complaint rank)",
        "",
        f"Linked campaigns: {doc['links'].get('linked_campaigns_by_starter')}. "
        "0.5 means no link between complaint volume and a recall in the next 12 months.",
        "",
        "| Cutoff year | Rows | Manufacturer recall rows | AUC | NHTSA-started recall rows | AUC |",
        "|---|---|---|---|---|---|",
    ]
    for e in doc["complaint_signal_by_starter"]:
        fmt = lambda v: "n/a" if v is None else f"{v:.2f}"
        lines.append(
            f"| {e['year']} | {e['rows']} | {e['manufacturer_positive_rows']} | {fmt(e['manufacturer_auc'])} | "
            f"{e['nhtsa_positive_rows']} | {fmt(e['nhtsa_auc'])} |"
        )
    pm = doc.get("part_match")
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
    if doc["examples"]:
        lines += [
            "",
            "## Examples: rated High in the exam, then recalled for the part owners complained about",
            "",
            "| Car | Rated on | Complaints, last 3 months (3 before) | Top complaint part | Recall of that part |",
            "|---|---|---|---|---|",
        ]
        for e in doc["examples"]:
            lines.append(
                f"| {e['car_id']} | {e['cutoff']} | {e['complaints_3m']} ({e['complaints_prev_3m']}) | "
                f"{e['top_component_12m']} ({e['top_component_share_12m']:.0%}) | "
                f"{e['matching_recall_date']} ({e['matching_recall_campaign']}) |"
            )
    lines.append("")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines))


def _plain(value):
    if isinstance(value, dt.date):
        return str(value)
    if isinstance(value, float):
        return round(value, 4)
    return value


def main():
    table = pl.read_parquet(FEATURES_FILE)
    meta = json.loads(META_FILE.read_text())

    # 1. Choose on the tuning years, and refuse a model that loses to a rule.
    tuning, tuning_rules, held_out = tune(table)
    best, choice_checks = choose_model(tuning, held_out)
    gate, best = check_beats_rules([best], tuning_rules)
    final_set, final_name = best["feature_set"], best["model"]
    chosen, set_checks = best_per_feature_set(tuning, held_out)

    # 2. The record: every year judged the same way, and the 2025 exam.
    record = backtest(table, final_set, final_name)
    train, test, scores, results, fitted = exam(table, chosen)
    y, groups, dates = test[LABEL].to_numpy(), groups_of(test), test["cutoff"].to_numpy()
    final_key = f"{final_set}:{final_name}"

    comparisons = {}
    for with_set, without_set in COMPLAINT_PAIRS:
        a = f"{with_set}:{chosen[with_set]['model']}"
        b = f"{without_set}:{chosen[without_set]['model']}"
        comparisons[f"{with_set} vs {without_set} (do complaints help?)"] = bootstrap_difference(
            y, groups, scores[a], scores[b], dates
        )
    for baseline in BASELINES:
        comparisons[f"final model vs {baseline}"] = bootstrap_difference(
            y, groups, scores[final_key], scores[baseline], dates
        )
    first_design = f"v0_no_complaints:{chosen['v0_no_complaints']['model']}"
    comparisons["final model vs first design (v0)"] = bootstrap_difference(
        y, groups, scores[final_key], scores[first_design], dates
    )

    exam_model, exam_columns, exam_categories = fitted[final_set]
    importances = importance(exam_model, test, final_set, exam_columns, exam_categories)

    # 3. Descriptions of the data (not models).
    signal = complaint_signal_by_starter(table)
    inputs = load_inputs()
    parts_check = part_match(table, inputs["recall_parts"])

    exam_scored = test.with_columns(pl.Series("score_final", scores[final_key]))
    examples = find_examples(exam_scored, "score_final", inputs["recall_parts"])
    exam_scored.write_parquet(EXAM_FILE)

    # 4. The final model, refit on every labelled row.
    model, columns, categories, trained_through = train_final(table, final_set, final_name)
    version = model_version(final_set, final_name, meta["data_end"])
    tier_track_record = {b["year"]: b["tiers"] for b in record}
    tiers_summary = tier_summary(record)
    tiers_by_make = make_tier_summary(record)

    MODEL_DIR.mkdir(parents=True, exist_ok=True)
    joblib.dump(
        {
            "model": model,
            "features": FEATURE_SETS[final_set]["inputs"],
            "columns": columns,
            "categories": categories,
            "feature_set": final_set,
            "model_name": final_name,
            "model_version": version,
            "trained_through_cutoff": str(trained_through),
            "top_share": TOP_SHARE,
            "tier_track_record": tier_track_record,
            "tier_summary": tiers_summary,
            "tier_track_record_by_make": tiers_by_make,
        },
        MODEL_FILE,
    )

    doc = {
        "model_version": version,
        "horizon_months": HORIZON_MONTHS,
        "data_end": meta["data_end"],
        "links": meta,
        "tuning_folds": [[str(a), [str(b), str(c)]] for a, (b, c) in TUNING_FOLDS],
        "splits": {k: [str(a) if a else None, str(b)] for k, (a, b) in SPLITS.items()},
        "rows": {"exam_train": train.height, "exam": test.height,
                 "final_train": table.filter(pl.col(LABEL).is_not_null()).height},
        "tuning": tuning,
        "tuning_rules": tuning_rules,
        "gate": gate,
        "model_choice": {
            "rule": "a more complex model replaces the simpler one only if the bootstrap 95% interval "
                    "for its advantage in the average of the tuning years' average precision excludes 0",
            "rule_added": "2026-12-01, after a retrain in which boosting beat logistic regression by 0.002; "
                          "first measured on pooled rows (+0.018, interval +0.001 to +0.036), then changed "
                          "to the per-year average that selection and the dashboard's within-date tiers use",
            "checks": choice_checks,
            "checks_per_feature_set": set_checks,
        },
        "chosen_per_feature_set": chosen,
        "backtest": record,
        "exam": results[final_key],
        "exam_results": results,
        "comparisons": comparisons,
        "importance": importances,
        "complaint_signal_by_starter": signal,
        "part_match": parts_check,
        "final_model": {"feature_set": final_set, "model": final_name, "trained_through_cutoff": str(trained_through)},
        "tier_track_record": tier_track_record,
        "tier_summary": tiers_summary,
        "tier_track_record_by_make": tiers_by_make,
        "examples": [{k: _plain(v) for k, v in row.items()} for row in examples.to_dicts()],
    }
    METRICS_FILE.write_text(json.dumps(doc, indent=2, default=str))
    write_results(doc)

    print("RECALL RADAR TRAINING")
    print(f"Chosen on 2021-2023: {gate['model']}  (average precision {gate['model_average_precision']:.3f}, "
          f"ROC AUC {gate['model_roc_auc']:.3f})")
    for c in choice_checks:
        lo, hi = c["average_precision_diff_95ci"]
        print(f"Simpler model first: {c['challenger']} vs {c['incumbent']}: average precision "
              f"{c['average_precision_diff']:+.3f} (95% interval {lo:+.3f} to {hi:+.3f}) -> "
              f"{'replaces it' if c['replaced'] else 'keeps the simpler model'}")
    print(f"Best simple rule:    average precision {gate['rule_average_precision']:.3f}, "
          f"ROC AUC {gate['rule_roc_auc']:.3f}  -> beats the rule: {'yes' if gate['passed'] else 'no'}")
    print("\nEvery year (model vs best rule, ROC AUC; tiers = share recalled):")
    for b in record:
        rules = {k: v for k, v in b["results"].items() if k != "model"}
        best_rule = max(rules.values(), key=lambda m: m["roc_auc"])["roc_auc"]
        t = b["tiers"]
        print(f"  {b['year']}: model {b['results']['model']['roc_auc']:.3f}  rule {best_rule:.3f}   "
              f"High {t['High']['recall_rate']:.0%}  Medium {t['Medium']['recall_rate']:.0%}  Low {t['Low']['recall_rate']:.0%}")
    d = comparisons["v2_timing_with_complaints vs v2_timing (do complaints help?)"]
    print("\nScores as percentages? (share really recalled vs the model's average score)")
    for b in record:
        print(f"  {b['year']}: recalled {b['base_rate']:.0%}, average score {b['average_score']:.0%}")
    print("\nWhat each tier has meant, 2021-2025 (share recalled within 12 months):")
    for name in [n for n, _ in TIERS] + ["All cars"]:
        t = tiers_summary[name]
        print(f"  {name:8} {t['lowest']:.0%} to {t['highest']:.0%} (average {t['average']:.0%})")
    close = tiers_summary["closest_call"]
    print(f"  In the right order every year: {'yes' if tiers_summary['in_order_every_year'] else 'no'} "
          f"(closest call: {close['tiers']} in {close['year']}, {close['gap'] * 100:.1f} points apart)")
    print("\nBy make (share recalled within 12 months, High / Medium / Low):")
    for make, e in sorted(tiers_by_make.items()):
        cells = "  ".join(f"{e[t]['recall_rate']:.0%}" if t in e else " n/a" for t in [n for n, _ in TIERS])
        print(f"  {make_display_name(make):14} {cells}   {e['status'].replace('_', ' ')}")
    print(f"\nComplaints effect (2025): ROC AUC {d['roc_auc_diff']:+.3f} "
          f"(95% interval {d['roc_auc_diff_95ci'][0]:+.3f} to {d['roc_auc_diff_95ci'][1]:+.3f})")
    print(f"Final model: version {version}")
    print(f"Saved: {MODEL_FILE.relative_to(ROOT)}, {METRICS_FILE.relative_to(ROOT)}, {RESULTS_FILE.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
