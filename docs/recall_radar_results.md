# Recall Radar results

Written by `python -m src.ml.train` from `models/recall_radar/metrics.json`. Do not edit by hand.

Question: will a car (make + model + model year) get a new recall in the next 12 months?
Model: **v2-logistic_C1-data20261112** (v2_timing / logistic_C1). Data end: 2026-11-12.

## Model choice (tuning years 2021, 2022 and 2023 only)

Chosen: **v2_timing:logistic_C1**, average precision 0.661, ROC AUC 0.687. Best simple rule: baseline_recent_recalls (average precision 0.599) and baseline_newest_recall_or_launch (ROC AUC 0.653). Beats the best rule on both: **yes**.

| Input set | Model | Average precision | ROC AUC | Top-15% precision (per date) | Per year |
|---|---|---|---|---|---|
| v2_timing | logistic_C1 | 0.661 | 0.687 | 72.4% | 0.695, 0.672, 0.616 |
| v2_timing | logistic_C0.05 | 0.660 | 0.683 | 72.1% | 0.693, 0.670, 0.616 |
| v2_timing | boosting_large | 0.653 | 0.676 | 73.0% | 0.661, 0.660, 0.636 |
| v2_timing | boosting_medium | 0.648 | 0.670 | 72.0% | 0.635, 0.659, 0.649 |
| v2_timing_with_complaints | logistic_C1 | 0.647 | 0.668 | 71.1% | 0.692, 0.647, 0.600 |
| v2_timing | boosting_small | 0.645 | 0.666 | 72.9% | 0.612, 0.667, 0.657 |
| v0_no_complaints | logistic_C1 | 0.641 | 0.661 | 68.8% | 0.638, 0.674, 0.612 |
| v0_no_complaints | logistic_C0.05 | 0.639 | 0.662 | 70.0% | 0.641, 0.658, 0.616 |
| v2_timing_with_complaints | boosting_small | 0.638 | 0.665 | 70.2% | 0.610, 0.667, 0.638 |
| v0_no_complaints | boosting_large | 0.637 | 0.658 | 72.3% | 0.650, 0.635, 0.627 |
| v2_timing_with_complaints | logistic_C0.05 | 0.637 | 0.657 | 70.5% | 0.668, 0.643, 0.600 |
| v1_with_complaints | logistic_C1 | 0.636 | 0.660 | 69.1% | 0.641, 0.659, 0.609 |
| v0_no_complaints | boosting_medium | 0.636 | 0.652 | 73.4% | 0.635, 0.647, 0.626 |
| v1_with_complaints | logistic_C0.05 | 0.629 | 0.652 | 67.4% | 0.628, 0.645, 0.613 |
| v2_timing_with_complaints | boosting_large | 0.628 | 0.656 | 68.5% | 0.645, 0.630, 0.610 |
| v0_no_complaints | boosting_small | 0.628 | 0.645 | 70.8% | 0.569, 0.676, 0.640 |
| v1_with_complaints | boosting_large | 0.626 | 0.653 | 68.4% | 0.630, 0.642, 0.605 |
| v1_with_complaints | boosting_medium | 0.625 | 0.655 | 71.8% | 0.627, 0.649, 0.600 |
| v2_timing_with_complaints | boosting_medium | 0.625 | 0.658 | 66.7% | 0.591, 0.658, 0.627 |
| v1_with_complaints | boosting_small | 0.624 | 0.649 | 70.0% | 0.564, 0.665, 0.642 |
| rule | baseline_newest_recall_or_launch | 0.582 | 0.653 | 60.2% | 0.610, 0.539, 0.597 |
| rule | baseline_recent_recalls | 0.599 | 0.606 | 70.9% | 0.638, 0.603, 0.557 |
| rule | baseline_most_complaints_6m | 0.539 | 0.547 | 58.3% | 0.498, 0.473, 0.645 |

## Every year, judged the same way (for the record, not used to choose)

Each year's model is trained only on cutoffs whose 12-month answers end before that year starts.

"Recalled" is the share of cars that really had a recall within 12 months; "Average score" is what the model's scores averaged. When they differ, a score is not a trustworthy percentage, which is why the dashboard shows tiers and their track record.

| Year | Rows | Recalled | Average score | Model ROC AUC | Best rule ROC AUC | Model top 15% | High | Medium | Low |
|---|---|---|---|---|---|---|---|---|---|
| 2021 | 956 | 52.2% | 73.7% | 0.695 | 0.660 | 75.8% | 77.8% | 62.6% | 35.5% |
| 2022 | 1332 | 45.4% | 72.9% | 0.713 | 0.641 | 75.0% | 73.0% | 56.1% | 29.2% |
| 2023 | 1696 | 47.6% | 50.0% | 0.654 | 0.657 | 66.5% | 66.9% | 53.2% | 37.6% |
| 2024 | 2056 | 32.0% | 46.5% | 0.733 | 0.702 | 65.2% | 64.6% | 38.1% | 17.5% |
| 2025 | 2236 | 45.1% | 40.1% | 0.682 | 0.682 | 60.7% | 61.1% | 58.8% | 30.6% |

## What each tier has meant (share of its cars recalled within 12 months, 2021–2025)

Shown on the dashboard instead of a percentage. Tiers in the right order every year: **yes**. Closest call: High vs Medium in 2025, 2.3 percentage points apart.

| Tier | Lowest year | Highest year | Average |
|---|---|---|---|
| High | 61.1% | 77.8% | 68.7% |
| Medium | 38.1% | 62.6% | 53.8% |
| Low | 17.5% | 37.6% | 30.1% |
| All cars | 32.0% | 52.2% | 44.4% |

## 2025 exam (2236 car-quarters, 45% had a recall within 12 months)

Looked at during the November 30, 2026 audit, before version 2 was designed; version 2 was chosen on the tuning years only.

| Method | Average precision | ROC AUC | Top-15% precision (per date) |
|---|---|---|---|
| v2_timing:logistic_C1 | 0.593 | 0.684 | 61.3% |
| baseline_newest_recall_or_launch | 0.612 | 0.682 | 65.2% |
| v2_timing_with_complaints:logistic_C1 | 0.573 | 0.653 | 62.8% |
| v0_no_complaints:logistic_C1 | 0.554 | 0.651 | 51.8% |
| v1_with_complaints:logistic_C1 | 0.553 | 0.650 | 54.2% |
| baseline_recent_recalls | 0.532 | 0.594 | 61.0% |
| baseline_most_complaints_6m | 0.477 | 0.525 | 52.7% |

## Differences on the exam (A minus B, 95% interval resampling whole models across years)

- v1_with_complaints vs v0_no_complaints (do complaints help?): ROC AUC -0.001 [-0.007, +0.007], average precision -0.001 [-0.008, +0.007], top-15% precision +2.6% [+0.0%, +5.6%]
- v2_timing_with_complaints vs v2_timing (do complaints help?): ROC AUC -0.032 [-0.062, -0.002], average precision -0.020 [-0.047, +0.010], top-15% precision -0.9% [-6.9%, +4.8%]
- final model vs baseline_newest_recall_or_launch: ROC AUC +0.003 [-0.023, +0.030], average precision -0.018 [-0.045, +0.009], top-15% precision -3.1% [-9.4%, +2.8%]
- final model vs baseline_recent_recalls: ROC AUC +0.090 [+0.053, +0.128], average precision +0.061 [+0.035, +0.087], top-15% precision +3.4% [-3.5%, +9.4%]
- final model vs baseline_most_complaints_6m: ROC AUC +0.160 [+0.099, +0.221], average precision +0.115 [+0.052, +0.176], top-15% precision +9.3% [-2.0%, +20.4%]
- final model vs first design (v0): ROC AUC +0.034 [-0.006, +0.075], average precision +0.039 [+0.001, +0.079], top-15% precision +9.9% [+1.5%, +18.6%]

## What the final model leans on (exam, permutation importance)

| Input | Drop in average precision when shuffled |
|---|---|
| log_age_capped | 0.0237 |
| recalls_12m | 0.0156 |
| model_months_since_last_recall | 0.0147 |
| log_months_since_recall_or_launch | 0.0089 |
| ever_recalled | 0.0000 |
| model_recalls_12m | -0.0039 |

## Complaints and who starts the recall (all labelled years, ROC AUC of complaint rank)

Linked campaigns: {'NHTSA': 19, 'MFR': 530}. 0.5 means no link between complaint volume and a recall in the next 12 months.

| Cutoff year | Rows | Manufacturer recall rows | AUC | NHTSA-started recall rows | AUC |
|---|---|---|---|---|---|
| 2019 | 200 | 89 | 0.53 | 0 | n/a |
| 2020 | 582 | 373 | 0.59 | 12 | 0.74 |
| 2021 | 956 | 499 | 0.48 | 4 | 0.80 |
| 2022 | 1332 | 603 | 0.51 | 1 | 0.88 |
| 2023 | 1696 | 789 | 0.64 | 30 | 0.74 |
| 2024 | 2056 | 607 | 0.61 | 102 | 0.69 |
| 2025 | 2236 | 710 | 0.62 | 446 | 0.40 |

## Is the recall about the part owners complained about most?

Car-quarters with at least 10 complaints in the past year that were followed by a recall within 12 months: 768. The recall involved the top complaint part in **18%** of them. If complaints said nothing about the part (top parts shuffled between cars), the rate would be about 11% (95% of shuffles between 9% and 13%).

## Examples: rated High in the exam, then recalled for the part owners complained about

| Car | Rated on | Complaints, last 3 months (3 before) | Top complaint part | Recall of that part |
|---|---|---|---|---|
| TOYOTA|TUNDRA|2024 | 2025-04-01 | 40 (14) | ENGINE (31%) | 2025-11-06 (25V767000) |
| HONDA|ACCORD|2023 | 2025-01-01 | 26 (13) | ELECTRICAL SYSTEM (36%) | 2025-11-13 (25V785000) |
| HONDA|PILOT|2025 | 2025-01-01 | 11 (7) | ELECTRICAL SYSTEM (32%) | 2025-01-23 (25V031000) |
| TOYOTA|TUNDRA|2023 | 2025-04-01 | 30 (22) | ENGINE (37%) | 2025-11-06 (25V767000) |
| TOYOTA|COROLLA|2023 | 2025-01-01 | 9 (8) | ELECTRICAL SYSTEM (26%) | 2025-09-11 (25V595000) |
