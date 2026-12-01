"""Tests for Recall Radar training and scoring (small made-up data, no files)."""

import datetime as dt

import numpy as np
import polars as pl
import pytest

from src.ml.features import CATEGORICAL, FEATURE_SETS, TIMING_FEATURES
from src.ml.train import (
    BACKTEST_YEARS,
    SPLITS,
    TUNING_FOLDS,
    ModelNotBetterThanRule,
    backtest_window,
    categories_of,
    check_beats_rules,
    check_no_overlap,
    encode,
    fit,
    groups_of,
    metrics,
    part_match,
    per_date_top_precision,
    predict,
    assign_tiers,
    bootstrap_difference,
    make_tier_summary,
    tier_counts_by_make,
    tier_rates,
    tier_summary,
    top_k_mask,
)

D = dt.date


def test_every_configured_split_leaves_a_full_year_gap():
    check_no_overlap(SPLITS["exam_train"][1], SPLITS["exam"][0])
    for train_end, (check_start, _) in TUNING_FOLDS:
        check_no_overlap(train_end, check_start)
    for year in BACKTEST_YEARS:
        train_end, test_start, test_end = backtest_window(year)
        assert train_end < test_start <= test_end


def test_overlapping_answer_windows_are_refused():
    with pytest.raises(AssertionError):
        check_no_overlap(D(2024, 4, 1), D(2025, 1, 1))


def test_top_k_mask_takes_the_top_share_and_breaks_ties_fairly():
    scores = np.array([0.9, 0.8, 0.1, 0.1, 0.1, 0.1, 0.1, 0.1, 0.1, 0.1])
    mask = top_k_mask(scores, share=0.2)
    assert mask.sum() == 2 and mask[0] and mask[1]
    tied = np.zeros(10)
    assert top_k_mask(tied, share=0.3).sum() == 3
    assert (top_k_mask(tied, share=0.3) == top_k_mask(tied, share=0.3)).all()  # seeded


def test_metrics_on_a_perfect_ranking():
    y = np.array([1, 1, 0, 0, 0, 0, 0, 0, 0, 0])
    m = metrics(y, np.linspace(1, 0, 10))
    assert m["base_rate"] == 0.2
    assert m["average_precision"] == 1.0
    assert m["roc_auc"] == 1.0
    assert m["precision_top15"] == 1.0  # top 2 rows (15% of 10, rounded)


def synthetic_table(n_cars=60, seed=0):
    """Car-quarters where a recent recall really does raise the chance of another."""
    rng = np.random.default_rng(seed)
    rows = []
    for car in range(n_cars):
        for q, cutoff in enumerate([D(2021, 1, 1), D(2021, 4, 1), D(2021, 7, 1), D(2021, 10, 1)]):
            recent = int(rng.integers(0, 3))
            p = 0.15 + 0.3 * recent
            rows.append(
                {
                    "car_id": f"MAKE{car % 3}|M{car}|2021",
                    "cutoff": cutoff,
                    "make": f"MAKE{car % 3}",
                    "body_type": ["car", "suv"][car % 2],
                    "age_months": 6.0 + 3 * q,
                    "n_variants": int(rng.integers(1, 8)),
                    "is_hybrid": int(car % 4 == 0),
                    "recalls_total": recent + int(rng.integers(0, 2)),
                    "recalls_12m": recent,
                    "ever_recalled": int(recent > 0),
                    "months_since_last_recall_or_launch": float(rng.uniform(0, 12)),
                    "complaints_3m_rank": float(rng.uniform()),
                    "complaints_12m_rank": float(rng.uniform()),
                    "complaint_trend": float(rng.normal()),
                    "crash_share_12m": 0.0,
                    "injury_share_12m": 0.0,
                    "any_fire_12m": 0,
                    "n_components_12m_rank": float(rng.uniform()),
                    "top_component_share_12m": float(rng.uniform()),
                    "log_months_since_recall_or_launch": float(np.log1p(rng.uniform(0, 12))),
                    "log_age_capped": float(np.log1p(min(6.0 + 3 * q, 48))),
                    "model_recalls_12m": recent + int(rng.integers(0, 2)),
                    "model_months_since_last_recall": float(rng.uniform(0, 60)),
                    "recall_next_12m": int(rng.uniform() < p),
                }
            )
    return pl.DataFrame(rows)


def test_encode_turns_categories_into_columns_and_ignores_unseen_values():
    table = synthetic_table(n_cars=6)
    categories = categories_of(table, CATEGORICAL)
    X, columns = encode(table, ["recalls_12m"], categories)
    assert columns[0] == "recalls_12m"
    assert X.shape == (table.height, 1 + sum(len(v) for v in categories.values()))

    unseen = table.head(1).with_columns(pl.lit("NEWMAKE").alias("make"))
    X_new, _ = encode(unseen, ["recalls_12m"], categories)
    make_cols = [i for i, c in enumerate(columns) if c.startswith("make=")]
    assert X_new[0, make_cols].sum() == 0
    assert set(CATEGORICAL) == {c.split("=")[0] for c in columns if "=" in c}


@pytest.mark.parametrize("model_name", ["logistic_C1", "boosting_small"])
@pytest.mark.parametrize("set_name", ["v1_with_complaints", "v2_timing"])
def test_models_learn_a_real_signal(model_name, set_name):
    table = synthetic_table(n_cars=150)
    train = table.filter(pl.col("cutoff") <= D(2021, 4, 1))
    test = table.filter(pl.col("cutoff") > D(2021, 4, 1))

    model, columns, categories = fit(model_name, set_name, train)
    scores = predict(model, test, set_name, categories)
    assert columns[: len(FEATURE_SETS[set_name]["inputs"])] == FEATURE_SETS[set_name]["inputs"]

    assert scores.shape == (test.height,)
    assert ((scores >= 0) & (scores <= 1)).all()
    assert metrics(test["recall_next_12m"], scores)["roc_auc"] > 0.6


def test_part_match_counts_recalls_of_the_complained_about_part():
    table = pl.DataFrame(
        {
            "car_id": ["A", "B"],
            "cutoff": [D(2024, 1, 1), D(2024, 1, 1)],
            "recall_next_12m": [1, 1],
            "complaints_12m": [20, 20],
            "top_component_12m": ["AIR BAGS", "SERVICE BRAKES"],
        }
    )
    parts = pl.DataFrame(
        {
            "car_id": ["A", "B"],
            "campaign_number": ["24V1", "24V2"],
            "part": ["AIR BAGS", "ENGINE"],
            "report_date": [D(2024, 5, 1), D(2024, 6, 1)],
        }
    )
    result = part_match(table, parts, min_complaints=10, n_shuffles=50)
    assert result["rows"] == 2
    assert result["match_rate"] == 0.5


def test_version_2_has_no_make_or_body_columns():
    table = synthetic_table(n_cars=30)
    _, columns, categories = fit("logistic_C1", "v2_timing", table)
    assert categories == {}
    assert columns == TIMING_FEATURES


def rule_row(name, ap, auc):
    return {"rule": name, "average_precision": ap, "roc_auc": auc}


def model_row(ap, auc):
    return {"feature_set": "v2_timing", "model": "logistic_C1", "average_precision": ap, "roc_auc": auc}


def test_a_model_that_beats_every_rule_passes_the_gate():
    gate, best = check_beats_rules([model_row(0.66, 0.69)], [rule_row("a", 0.60, 0.65), rule_row("b", 0.58, 0.67)])
    assert gate["passed"] and best["model"] == "logistic_C1"


@pytest.mark.parametrize("model_ap, model_auc", [(0.59, 0.70), (0.66, 0.66)])
def test_a_model_that_loses_to_a_rule_is_refused(model_ap, model_auc):
    with pytest.raises(ModelNotBetterThanRule):
        check_beats_rules([model_row(model_ap, model_auc)], [rule_row("a", 0.60, 0.65), rule_row("b", 0.58, 0.67)])


def test_top_precision_is_ranked_within_each_date():
    # Date 1: the top car was recalled. Date 2: the top car wasn't.
    y = [1, 0, 0, 0, 1, 0]
    scores = [0.9, 0.1, 0.2, 0.3, 0.1, 0.2]
    dates = ["d1", "d1", "d1", "d2", "d2", "d2"]
    assert per_date_top_precision(y, scores, dates, share=0.34) == pytest.approx(0.5)


def test_tier_rates_rank_within_each_date():
    rows = pl.DataFrame(
        {
            "cutoff": [D(2025, 1, 1)] * 20,
            "recall_next_12m": [1, 1, 1] + [1, 0] * 3 + [0] * 11,
        }
    )
    scores = np.linspace(1, 0, 20)  # already sorted from riskiest to safest
    rates = tier_rates(rows, scores)
    assert rates["High"]["rows"] == 3 and rates["High"]["recall_rate"] == 1.0
    assert rates["Medium"]["rows"] == 7
    assert rates["Low"]["rows"] == 10 and rates["Low"]["recall_rate"] == 0.0


def test_assign_tiers_ranks_each_date_separately_and_keeps_ties_together():
    # 20 cars on each of two dates; the second date's scores are all lower,
    # but its riskiest cars must still be High on their own date.
    first = np.linspace(0.9, 0.5, 20)
    second = first - 0.4
    second[1] = second[0]  # a tie at the very top
    df = pl.DataFrame(
        {
            "cutoff": [D(2025, 1, 1)] * 20 + [D(2025, 4, 1)] * 20,
            "score": np.concatenate([first, second]),
        }
    )
    out = assign_tiers(df, "score")
    for date in (D(2025, 1, 1), D(2025, 4, 1)):
        levels = out.filter(pl.col("cutoff") == date)["risk_level"].value_counts()
        assert dict(levels.iter_rows()) == {"High": 3, "Medium": 7, "Low": 10}
    tied = out.filter(pl.col("cutoff") == D(2025, 4, 1)).head(2)
    assert tied["share_scored_higher"].to_list() == [0.0, 0.0]
    assert tied["risk_level"].to_list() == ["High", "High"]


def test_assign_tiers_treats_scores_equal_to_3_decimals_as_a_tie():
    # The database keeps 3 decimals, so 0.6501 and 0.6504 are the same score
    # there; the tiers must treat them the same way here.
    df = pl.DataFrame({"cutoff": [D(2025, 1, 1)] * 4, "score": [0.9, 0.6504, 0.6501, 0.1]})
    out = assign_tiers(df, "score")
    assert out["share_scored_higher"].to_list() == [0.0, 0.25, 0.25, 0.75]


def _year(year, high, medium, low, base):
    tiers = {"High": high, "Medium": medium, "Low": low}
    return {"year": year, "base_rate": base,
            "tiers": {k: {"rows": 10, "recall_rate": v} for k, v in tiers.items()}}


def test_tier_summary_reports_each_tiers_range_across_years():
    record = [_year(2021, 0.8, 0.6, 0.3, 0.5), _year(2022, 0.6, 0.5, 0.2, 0.4)]
    out = tier_summary(record)
    assert out["years"] == [2021, 2022]
    assert out["High"] == {"lowest": 0.6, "highest": 0.8, "average": 0.7}
    assert out["All cars"] == {"lowest": 0.4, "highest": 0.5, "average": 0.45}
    assert out["in_order_every_year"] is True
    assert out["closest_call"] == {"tiers": "High vs Medium", "year": 2022, "gap": 0.1}


def test_tier_summary_notices_a_year_where_the_order_broke():
    record = [_year(2021, 0.8, 0.6, 0.3, 0.5), _year(2022, 0.5, 0.55, 0.2, 0.4)]
    out = tier_summary(record)
    assert out["in_order_every_year"] is False
    assert out["closest_call"]["year"] == 2022 and out["closest_call"]["gap"] < 0


def test_resampling_groups_put_every_model_year_together():
    df = pl.DataFrame({"car_id": ["HONDA|CR-V|2023", "HONDA|CR-V|2024", "TOYOTA|RAV4|2023"]})
    assert groups_of(df).tolist() == ["HONDA|CR-V", "HONDA|CR-V", "TOYOTA|RAV4"]


def _make_year(year, makes):
    """makes: {make: (high_rate, medium_rate, low_rate)} with 10 rows per tier."""
    return {
        "year": year,
        "tiers_by_make": {
            make: {t: {"rows": 10, "recalled": round(r * 10)} for t, r in zip(["High", "Medium", "Low"], rates)}
            for make, rates in makes.items()
        },
    }


def test_make_tier_summary_flags_makes_where_tiers_did_not_separate():
    record = [
        _make_year(2024, {"TOYOTA": (0.8, 0.5, 0.3), "AUDI": (0.6, 0.6, 0.3), "HONDA": (0.6, 0.5, 0.7)}),
        _make_year(2025, {"TOYOTA": (0.8, 0.5, 0.3), "AUDI": (0.5, 0.6, 0.3), "HONDA": (0.5, 0.6, 0.6)}),
    ]
    # BMW: High only 2 points above Medium still counts as "about the same"
    record[0]["tiers_by_make"]["BMW"] = {t: {"rows": 100, "recalled": r} for t, r in
                                         zip(["High", "Medium", "Low"], [52, 50, 30])}
    out = make_tier_summary(record)
    assert out["TOYOTA"]["status"] == "in_order" and out["TOYOTA"]["note"] is None
    assert out["TOYOTA"]["High"] == {"rows": 20, "recall_rate": 0.8}
    assert out["AUDI"]["status"] == "partly_separated" and "High and Medium Audi" in out["AUDI"]["note"]
    assert out["HONDA"]["status"] == "not_separated" and "did not separate Honda" in out["HONDA"]["note"]
    assert out["HONDA"]["All"] == {"rows": 60, "recall_rate": 0.5833}
    assert out["BMW"]["status"] == "partly_separated"


def test_tiers_by_make_are_still_set_among_all_cars():
    # Make A has the 3 highest scores of 20 cars, so all its cars are High,
    # even though within make A alone they would be split.
    rows = pl.DataFrame(
        {
            "cutoff": [D(2025, 1, 1)] * 20,
            "make": ["A"] * 3 + ["B"] * 17,
            "recall_next_12m": [1] * 20,
        }
    )
    counts = tier_counts_by_make(rows, np.linspace(1, 0, 20))
    assert counts["A"] == {"High": {"rows": 3, "recalled": 3}}
    assert counts["B"]["Medium"]["rows"] == 7 and counts["B"]["Low"]["rows"] == 10


def test_bootstrap_ranks_the_top_15_percent_within_each_date():
    # On each date the model's top car is recalled and the rule's is not.
    # Pooled over both dates the rule's top cars would come from date 1 only.
    dates = np.array([D(2025, 1, 1)] * 10 + [D(2025, 4, 1)] * 10)
    y = np.array(([1] + [0] * 9) * 2)
    model = np.r_[np.linspace(1, 0.5, 10), np.linspace(0.4, 0.0, 10)]
    rule = np.r_[np.linspace(0.5, 1, 10), np.linspace(0.0, 0.4, 10)]
    groups = np.arange(20) % 5
    out = bootstrap_difference(y, groups, model, rule, dates, n=50)
    assert out["precision_top15_diff"] > 0.5
    same = bootstrap_difference(y, groups, model, model, dates, n=20)
    assert same["precision_top15_diff"] == 0 and same["roc_auc_diff"] == 0


def test_make_tier_note_says_when_high_was_below_medium():
    """Audi after the plug-in fix: High 49%, Medium 57%. That is not "about equally"."""
    record = [_make_year(2025, {"AUDI": (0.5, 0.6, 0.3), "LEXUS": (0.7, 0.3, 0.4)})]
    out = make_tier_summary(record)
    assert out["AUDI"]["status"] == "partly_separated"
    assert out["AUDI"]["note"] == (
        "In 2025–2025, High Audi cars got recalls less often than Medium ones "
        "(50% against 60%); Low ones less often still (30%)."
    )
    assert "about equally" not in out["AUDI"]["note"]
    assert "Low Lexus cars got recalls more often than Medium ones" in out["LEXUS"]["note"]
