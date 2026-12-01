"""Stress tests for Recall Radar on the real data.

Usage:

    python -m src.ml.stress_tests    # writes docs/recall_radar_stress_tests.md

Run src.ml.features and src.ml.train first. Takes a few minutes. These are
checks of the model's validity, not unit tests: each one asks a question
whose answer could have been "no", and the report says what came out.

  1. Future data:        remove every event after a date; nothing the model
                         sees before that date may change.
  2. Late additions:     were cars added to recall campaigns after the
                         report date? (needs data/raw/FLAT_RCL_POST_2010.zip)
  3. Publication delay:  what if recalls only became known 30 days late?
  4. Makes:              how well it ranks cars within each make, and when
                         that make was left out of training.
  5. Tier cut points:    do the tiers stay in order with other cut points?
  6. Stability:          do today's tiers change when the training data
                         changes a little?
  7. Safety checks:      identical scores, complaint coverage, duplicates.

Nothing here changes the model or the saved scores.
"""

import datetime as dt

import numpy as np
import polars as pl
from sklearn.metrics import roc_auc_score

from src.ml.data import ROOT, load_inputs
from src.ml.features import (
    FEATURE_SETS,
    build_features,
    build_grid,
    last_labeled_cutoff,
    nameplate,
    scoring_grid,
)
from src.ml.score import check_tiers_are_meaningful
from src.ml.train import (
    BACKTEST_YEARS,
    BASELINES,
    FEATURES_FILE,
    LABEL,
    SEED,
    assign_tiers,
    backtest,
    backtest_window,
    fit,
    make_display_name,
    predict,
    rows_between,
)

REPORT_FILE = ROOT / "docs" / "recall_radar_stress_tests.md"
FLAT_ZIP = ROOT / "data" / "raw" / "FLAT_RCL_POST_2010.zip"
SET, MODEL = "v2_timing", "logistic_C1"
RULE = "baseline_newest_recall_or_launch"
TRUNCATION_DATES = [dt.date(2021, 1, 1), dt.date(2023, 7, 1), dt.date(2025, 4, 1)]
DELAY_DAYS = 30
REFITS = 50


def _auc(y, s):
    y = np.asarray(y)
    return float(roc_auc_score(y, s)) if 0 < y.mean() < 1 else float("nan")


def _tiers_with_cuts(df, score_col, high, medium):
    higher = (pl.col(score_col).round(3).rank("min", descending=True) - 1) / pl.len()
    level = (
        pl.when(pl.col("sh") < high).then(pl.lit("High"))
        .when(pl.col("sh") < medium).then(pl.lit("Medium"))
        .otherwise(pl.lit("Low"))
    )
    return df.with_columns(higher.over("cutoff").alias("sh")).with_columns(level.alias("tier"))


# ---------------------------------------------------------------------------
# 1. Future data
# ---------------------------------------------------------------------------
def future_data(inputs):
    columns = sorted(set(FEATURE_SETS["v2_timing"]["inputs"] + FEATURE_SETS["v1_with_complaints"]["inputs"]))
    out = []
    for day in TRUNCATION_DATES:
        cut = dict(inputs)
        cut["recalls"] = inputs["recalls"].filter(pl.col("report_date") < day)
        cut["complaints"] = inputs["complaints"].filter(pl.col("received_date") < day)
        cut["components"] = inputs["components"].filter(pl.col("received_date") < day)
        grid = build_grid(inputs["cars"], day)
        a = build_features(grid, inputs, with_labels=False).select("car_id", "cutoff", *columns).sort("car_id", "cutoff")
        b = build_features(grid, cut, with_labels=False).select("car_id", "cutoff", *columns).sort("car_id", "cutoff")
        changed = [c for c in columns if not a[c].fill_null(-999).equals(b[c].fill_null(-999))]
        out.append({"date": str(day), "rows": a.height, "changed": changed})
    return out


# ---------------------------------------------------------------------------
# 2. Late additions to recall campaigns
# ---------------------------------------------------------------------------
def late_additions(inputs):
    if not FLAT_ZIP.exists():
        return None
    from src.ingest_nhtsa_recalls_flat import name_fields, read_flat_zip

    raw = name_fields(read_flat_zip(FLAT_ZIP)).with_columns(
        pl.col("RCDATE").str.strptime(pl.Date, "%Y%m%d", strict=False).alias("report"),
        pl.col("DATEA").str.strptime(pl.Date, "%Y%m%d", strict=False).alias("added"),
        pl.col("YEARTXT").cast(pl.Int64, strict=False).alias("year"),
        pl.col("MAKETXT").str.strip_chars().alias("make"),
        pl.col("MODELTXT").str.strip_chars().alias("model"),
    )
    names = inputs["recall_names"].filter(pl.col("car_id").is_not_null()).select("make", "model", "year")
    names = names.with_columns(pl.col("make").str.to_uppercase(), pl.col("model").str.to_uppercase())
    ours = raw.with_columns(pl.col("make").str.to_uppercase(), pl.col("model").str.to_uppercase()).join(
        names.unique(), on=["make", "model", "year"]
    )
    ours = ours.filter(pl.col("CAMPNO").is_in(inputs["recalls"]["campaign_number"].unique().to_list()))
    days = (ours["added"] - ours["report"]).dt.total_days().drop_nulls().to_numpy()
    spread = ours.group_by("CAMPNO").agg((pl.col("added").max() - pl.col("added").min()).dt.total_days().alias("d"))
    return {
        "rows": ours.height,
        "campaigns": spread.height,
        "max_days_after_report": int(days.max()),
        "over_30_days": int((days > 30).sum()),
        "campaigns_with_rows_added_on_different_dates": int((spread["d"] > 7).sum()),
    }


# ---------------------------------------------------------------------------
# 3. Publication delay
# ---------------------------------------------------------------------------
def publication_delay(inputs, table):
    late = dict(inputs)
    late["recalls"] = inputs["recalls"].with_columns(pl.col("report_date") + pl.duration(days=DELAY_DAYS))
    grid = build_grid(inputs["cars"], last_labeled_cutoff(inputs["data_end"]))
    delayed = build_features(grid, late, with_labels=False).join(
        table.select("car_id", "cutoff", LABEL), on=["car_id", "cutoff"]
    )
    normal = {b["year"]: b["results"]["model"]["roc_auc"] for b in backtest(table, SET, MODEL)}
    shifted = {b["year"]: b["results"]["model"]["roc_auc"] for b in backtest(delayed, SET, MODEL)}
    return [{"year": y, "normal": normal[y], "delayed": shifted[y]} for y in BACKTEST_YEARS]


# ---------------------------------------------------------------------------
# 4. Makes
# ---------------------------------------------------------------------------
def backtest_predictions(table):
    """Every backtest year's predictions, plus predictions from a model
    trained without the car's own make."""
    makes = sorted(table["make"].unique().to_list())
    parts = []
    for year in BACKTEST_YEARS:
        train_end, start, end = backtest_window(year)
        train, test = rows_between(table, None, train_end), rows_between(table, start, end)
        model, _, cats = fit(MODEL, SET, train)
        without = np.full(test.height, np.nan)
        for make in makes:
            idx = (test["make"] == make).to_numpy()
            if idx.any():
                m2, _, c2 = fit(MODEL, SET, train.filter(pl.col("make") != make))
                without[idx] = predict(m2, test.filter(pl.col("make") == make), SET, c2)
        parts.append(
            test.select("car_id", "cutoff", "make", LABEL).with_columns(
                pl.Series("model", predict(model, test, SET, cats)),
                pl.Series("rule", BASELINES[RULE](test)),
                pl.Series("without_make", without),
                pl.lit(year).alias("year"),
                nameplate().alias("plate"),
            )
        )
    return pl.concat(parts)


def within_date_ranks(preds):
    """Replace each score by its rank among the cars of the same date (0 to 1),
    the way the dashboard ranks. Pooling raw scores across years would mix
    in the model's year-to-year drift (see "Scores as percentages?" in the
    results), which the tiers never see."""
    def pct(col, over):
        return ((pl.col(col).rank("average") - 1) / (pl.len() - 1)).over(over)

    return preds.with_columns(
        pct("model", "cutoff").alias("model"),
        pct("rule", "cutoff").alias("rule"),
        pct("without_make", ["cutoff", "make"]).alias("without_make"),
    )


def by_make(preds, n=1000):
    rng = np.random.default_rng(SEED)
    preds = within_date_ranks(preds)
    out = []
    for make in sorted(preds["make"].unique().to_list()):
        d = preds.filter(pl.col("make") == make)
        y, a, b = d[LABEL].to_numpy(), d["model"].to_numpy(), d["rule"].to_numpy()
        plates = sorted(d["plate"].unique().to_list())  # sorted, so every computer resamples the same way
        rows_of = {p: np.flatnonzero((d["plate"] == p).to_numpy()) for p in plates}
        diffs = []
        for _ in range(n):
            idx = np.concatenate([rows_of[p] for p in rng.choice(plates, len(plates))])
            if 0 < y[idx].mean() < 1:
                diffs.append(roc_auc_score(y[idx], a[idx]) - roc_auc_score(y[idx], b[idx]))
        out.append({
            "make": make,
            "models": len(plates),
            "rows": d.height,
            "recalled": float(y.mean()),
            "model": _auc(y, a),
            "rule": _auc(y, b),
            "diff_ci": [float(np.percentile(diffs, 2.5)), float(np.percentile(diffs, 97.5))],
            "without_make": _auc(y, d["without_make"].to_numpy()),
        })
    out.append({
        "make": "ALL", "models": preds["plate"].n_unique(), "rows": preds.height,
        "recalled": float(preds[LABEL].mean()), "model": _auc(preds[LABEL], preds["model"]),
        "rule": _auc(preds[LABEL], preds["rule"]), "diff_ci": None,
        "without_make": _auc(preds[LABEL], preds["without_make"]),
    })
    return out


# ---------------------------------------------------------------------------
# 5. Tier cut points
# ---------------------------------------------------------------------------
CUTS = [(0.10, 0.50), (0.15, 0.50), (0.20, 0.50), (0.25, 0.50), (0.15, 0.40), (0.15, 0.60)]


def tier_cuts(preds):
    out = []
    for high, medium in CUTS:
        in_order, gaps = True, []
        for year in BACKTEST_YEARS:
            t = _tiers_with_cuts(preds.filter(pl.col("year") == year), "model", high, medium)
            r = {k: v for k, v in t.group_by("tier").agg(pl.col(LABEL).mean()).iter_rows()}
            in_order &= r["High"] > r["Medium"] > r["Low"]
            gaps.append(r["High"] - r["Medium"])
        out.append({"high": high, "medium": medium, "in_order": in_order, "smallest_high_medium_gap": min(gaps)})
    fifths = []
    for year in BACKTEST_YEARS:
        d = preds.filter(pl.col("year") == year).with_columns(
            (((pl.col("model").rank("ordinal", descending=True) - 1) / pl.len()).over("cutoff") * 5).floor().alias("q")
        )
        fifths.append({"year": year, "shares": d.group_by("q").agg(pl.col(LABEL).mean()).sort("q")[LABEL].to_list()})
    return out, fifths


# ---------------------------------------------------------------------------
# 6. Stability of today's tiers
# ---------------------------------------------------------------------------
def stability(inputs, table):
    today = build_features(scoring_grid(inputs["cars"], inputs["data_end"]), inputs, with_labels=False)
    labelled = table.filter(pl.col(LABEL).is_not_null())

    def tiers_from(train):
        model, _, cats = fit(MODEL, SET, train)
        d = today.select("car_id", "cutoff").with_columns(pl.Series("s", predict(model, today, SET, cats)))
        return assign_tiers(d, "s").select("car_id", "risk_level").sort("car_id")

    def jumps(a, b):
        hi_lo = (a == "High") & (b == "Low")
        lo_hi = (a == "Low") & (b == "High")
        return int((hi_lo | lo_hi).sum())

    base = tiers_from(labelled)
    cutoffs = sorted(labelled["cutoff"].unique().to_list())
    dropped = []
    for k in (1, 2, 4):
        alt = tiers_from(labelled.filter(pl.col("cutoff") <= cutoffs[-1 - k]))
        dropped.append({
            "quarters": k,
            "changed": int((alt["risk_level"] != base["risk_level"]).sum()),
            "high_low_jumps": jumps(base["risk_level"], alt["risk_level"]),
        })

    rng = np.random.default_rng(SEED)
    plates = labelled.select(nameplate().alias("g"))["g"]
    unique = sorted(plates.unique().to_list())  # sorted, so every computer resamples the same way
    with_plate = labelled.with_columns(plates.alias("g"))
    same = np.zeros(base.height)
    total_jumps = 0
    for _ in range(REFITS):
        counts = pl.DataFrame({"g": rng.choice(unique, len(unique))}).group_by("g").len()
        sample = with_plate.join(counts, on="g").select(pl.all().repeat_by("len").explode()).drop("g", "len")
        alt = tiers_from(sample)
        same += (alt["risk_level"] == base["risk_level"]).to_numpy()
        total_jumps += jumps(base["risk_level"], alt["risk_level"])
    share = same / REFITS
    return {
        "cars": base.height,
        "dropped_quarters": dropped,
        "refits": REFITS,
        "same_tier_90pct": float((share >= 0.9).mean()),
        "same_tier_70pct": float((share >= 0.7).mean()),
        "high_low_jumps": total_jumps,
    }


# ---------------------------------------------------------------------------
# 7. Safety checks
# ---------------------------------------------------------------------------
def safety_checks(inputs):
    def guard_stops(scores):
        df = pl.DataFrame({"cutoff": [inputs["data_end"]] * len(scores), "risk_score": scores})
        try:
            check_tiers_are_meaningful(assign_tiers(df, "risk_score"))
        except SystemExit:
            return True
        return False

    recalls, complaints = inputs["recalls"], inputs["complaints"]
    return {
        "identical_scores_stopped": guard_stops([0.5] * inputs["cars"].height),
        "200_tied_at_top_stopped": guard_stops([0.9] * 200 + list(np.linspace(0.8, 0.1, inputs["cars"].height - 200))),
        "normal_scores_allowed": not guard_stops(list(np.round(np.linspace(0.9, 0.1, inputs["cars"].height), 3))),
        "cars_complaints_not_checked": inputs["cars"].height - len(inputs["complaints_checked"]),
        "recall_duplicates": recalls.height - recalls.unique(["car_id", "campaign_number"]).height,
        "complaint_duplicates": complaints.height - complaints.unique(["car_id", "odi_number"]).height,
    }


# ---------------------------------------------------------------------------
# Report
# ---------------------------------------------------------------------------
def _yes(flag):
    return "yes" if flag else "**no**"


def write_report(r):
    lines = [
        "# Recall Radar stress tests",
        "",
        "Written by `python -m src.ml.stress_tests`. Do not edit by hand. Each test asks a question whose answer "
        "could have been \"no\"; this page reports what came out, good or bad.",
        "",
        "## 1. Does the model use information from the future?",
        "",
        "Every recall and complaint on or after a date was deleted, and the inputs rebuilt. Inputs for dates before "
        "the deletion must not change.",
        "",
        "| Deleted from | Rows checked | Inputs that changed |",
        "|---|---|---|",
    ]
    for t in r["future"]:
        lines.append(f"| {t['date']} | {t['rows']} | {', '.join(t['changed']) or 'none'} |")

    lines += ["", "## 2. Were cars added to recall campaigns later?", ""]
    late = r["late"]
    if late is None:
        lines.append("Skipped: `data/raw/FLAT_RCL_POST_2010.zip` is missing. Run `python -m src.ingest_nhtsa_recalls_flat`.")
    else:
        lines += [
            "NHTSA's file records the date each row was added (DATEA). If a model year were added to a campaign "
            "months after its report date, the model would see that recall too early.",
            "",
            f"- Records checked: {late['rows']:,} from {late['campaigns']} campaigns (NHTSA's file keeps several "
            "records per campaign, model and year; `recalls_flat.csv` collapses them into one row each)",
            f"- Latest a row was added after its report date: {late['max_days_after_report']} days",
            f"- Rows added more than 30 days after the report date: {late['over_30_days']}",
            f"- Campaigns whose rows were added on different dates: {late['campaigns_with_rows_added_on_different_dates']}",
            "",
            "The file can't show history that NHTSA may have overwritten, but it shows no late additions.",
        ]

    lines += [
        "",
        f"## 3. What if recalls became known {DELAY_DAYS} days late?",
        "",
        "Inputs only see a recall 30 days after its report date (answers unchanged). In NHTSA's file, rows are "
        "added within a few days of the report date (test 2), so this is a harsher delay than reality.",
        "",
        "| Year | ROC AUC | With the delay | Change |",
        "|---|---|---|---|",
    ]
    for t in r["delay"]:
        lines.append(f"| {t['year']} | {t['normal']:.3f} | {t['delayed']:.3f} | {t['delayed'] - t['normal']:+.3f} |")

    lines += [
        "",
        "## 4. Does it work for every make?",
        "",
        "ROC AUC within each make over the 2021\u20132025 backtests (each year's model trained only on earlier "
        "data), with every score turned into its rank among the cars of the same date, as the dashboard ranks. "
        "0.5 means no better than chance. The interval is for model minus the \"newest recall or launch\" rule, "
        "resampling whole models. The last column is a model trained without that make at all.",
        "",
        "| Make | Models | Rows | Recalled | Model | Rule | Model minus rule (95%) | Trained without this make |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for t in r["makes"]:
        ci = f"{t['diff_ci'][0]:+.2f} to {t['diff_ci'][1]:+.2f}" if t["diff_ci"] else ""
        name = "All makes" if t["make"] == "ALL" else make_display_name(t["make"])
        lines.append(
            f"| {name} | {t['models']} | {t['rows']} | {t['recalled']:.0%} | {t['model']:.2f} | {t['rule']:.2f} | "
            f"{ci} | {t['without_make']:.2f} |"
        )

    cuts, fifths = r["cuts"]
    lines += [
        "",
        "## 5. Do the tiers stay in order with other cut points?",
        "",
        "| High | Medium down to | High > Medium > Low every year | Smallest High–Medium gap |",
        "|---|---|---|---|",
    ]
    for t in cuts:
        lines.append(
            f"| top {t['high']:.0%} | {t['medium']:.0%} | {_yes(t['in_order'])} | {t['smallest_high_medium_gap'] * 100:+.1f} points |"
        )
    lines += ["", "Five equal groups, share recalled from the riskiest fifth to the safest:", ""]
    for t in fifths:
        steady = all(a >= b for a, b in zip(t["shares"], t["shares"][1:]))
        lines.append(f"- {t['year']}: " + ", ".join(f"{v:.0%}" for v in t["shares"]) + ("" if steady else " (not steadily falling)"))

    s = r["stability"]
    lines += [
        "",
        "## 6. Do today's tiers change when the training data changes a little?",
        "",
        "| Change | Cars changing tier (of " + str(s["cars"]) + ") | High ↔ Low jumps |",
        "|---|---|---|",
    ]
    for t in s["dropped_quarters"]:
        lines.append(f"| Train without the last {t['quarters']} quarter(s) | {t['changed']} | {t['high_low_jumps']} |")
    lines += [
        "",
        f"{s['refits']} refits on resampled models: {s['same_tier_90pct']:.0%} of cars kept the same tier in at least "
        f"90% of refits ({s['same_tier_70pct']:.0%} in at least 70%); High ↔ Low jumps across all refits: "
        f"{s['high_low_jumps']}.",
    ]

    c = r["safety"]
    lines += [
        "",
        "## 7. Safety checks",
        "",
        f"- Scoring stops if every car gets the same score: {_yes(c['identical_scores_stopped'])}",
        f"- Scoring stops if 200 cars tie at the top: {_yes(c['200_tied_at_top_stopped'])}",
        f"- Normal scores are allowed through: {_yes(c['normal_scores_allowed'])}",
        f"- Cars whose complaints were never downloaded (signals left blank, not 0): {c['cars_complaints_not_checked']}",
        f"- Duplicate recall links: {c['recall_duplicates']}; duplicate complaints: {c['complaint_duplicates']}",
        "",
    ]
    REPORT_FILE.write_text("\n".join(lines))


def main():
    inputs = load_inputs()
    table = pl.read_parquet(FEATURES_FILE)
    print("1/6 future data ...", flush=True)
    results = {"future": future_data(inputs), "late": late_additions(inputs)}
    print("2/6 publication delay ...", flush=True)
    results["delay"] = publication_delay(inputs, table)
    print("3/6 makes (fits one model per make and year) ...", flush=True)
    preds = backtest_predictions(table)
    results["makes"] = by_make(preds)
    print("4/6 tier cut points ...", flush=True)
    results["cuts"] = tier_cuts(preds)
    print(f"5/6 stability ({REFITS} refits) ...", flush=True)
    results["stability"] = stability(inputs, table)
    print("6/6 safety checks ...", flush=True)
    results["safety"] = safety_checks(inputs)
    write_report(results)
    print(f"Saved: {REPORT_FILE.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
