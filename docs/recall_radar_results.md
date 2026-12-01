# Recall Radar results

Written by `python -m src.ml.train` from `models/recall_radar/metrics.json`. Do not edit by hand.

Question: will a car (make + model + model year) get a new recall in the next 12 months?
Model: **v2.1-logistic_C1-data20261112** (v2_timing / logistic_C1). Data end: 2026-11-12.

## Model choice (tuning years 2021, 2022 and 2023 only)

Chosen: **v2_timing:logistic_C1**, average precision 0.655, ROC AUC 0.675. Best simple rule: baseline_recent_recalls (average precision 0.597) and baseline_newest_recall_or_launch (ROC AUC 0.649). Beats the best rule on both: **yes**.

Simpler model first: a more complex model replaces the simpler one only if the bootstrap 95% interval for its advantage in the average of the tuning years' average precision excludes 0 (rule added 2026-12-01, after a retrain in which boosting beat logistic regression by 0.002; first measured on pooled rows (+0.018, interval +0.001 to +0.036), then changed to the per-year average that selection and the dashboard's within-date tiers use).

| Challenger | Current choice | Average precision (challenger vs current) | Advantage, per-year average (95% interval) | Pooled rows, first version (95% interval) | Replaces it? |
|---|---|---|---|---|---|
| v2_timing:boosting_large | v2_timing:logistic_C1 | 0.657 vs 0.655 | +0.002 (-0.015 to +0.020) | +0.018 (+0.001 to +0.036) | no |

| Input set | Model | Average precision | ROC AUC | Top-15% precision (per date) | Per year |
|---|---|---|---|---|---|
| v2_timing | boosting_large | 0.657 | 0.676 | 73.1% | 0.677, 0.680, 0.615 |
| v2_timing | logistic_C1 | 0.655 | 0.675 | 71.3% | 0.704, 0.677, 0.584 |
| v2_timing | logistic_C0.05 | 0.655 | 0.672 | 71.7% | 0.702, 0.674, 0.589 |
| v0_no_complaints | logistic_C1 | 0.654 | 0.664 | 70.6% | 0.655, 0.689, 0.617 |
| v0_no_complaints | logistic_C0.05 | 0.651 | 0.663 | 69.9% | 0.662, 0.671, 0.621 |
| v2_timing | boosting_small | 0.651 | 0.671 | 71.9% | 0.643, 0.672, 0.637 |
| v1_with_complaints | logistic_C1 | 0.647 | 0.661 | 70.6% | 0.655, 0.671, 0.617 |
| v0_no_complaints | boosting_medium | 0.646 | 0.657 | 73.2% | 0.656, 0.646, 0.635 |
| v2_timing_with_complaints | boosting_small | 0.644 | 0.664 | 71.3% | 0.648, 0.674, 0.611 |
| v1_with_complaints | logistic_C0.05 | 0.642 | 0.651 | 69.1% | 0.647, 0.658, 0.621 |
| v2_timing | boosting_medium | 0.636 | 0.661 | 68.6% | 0.605, 0.678, 0.627 |
| v2_timing_with_complaints | boosting_large | 0.635 | 0.654 | 68.5% | 0.650, 0.652, 0.604 |
| v2_timing_with_complaints | logistic_C1 | 0.635 | 0.651 | 70.5% | 0.701, 0.646, 0.558 |
| v1_with_complaints | boosting_small | 0.633 | 0.634 | 72.3% | 0.572, 0.694, 0.634 |
| v0_no_complaints | boosting_large | 0.632 | 0.654 | 71.1% | 0.636, 0.631, 0.629 |
| v1_with_complaints | boosting_medium | 0.631 | 0.652 | 71.5% | 0.660, 0.644, 0.591 |
| v1_with_complaints | boosting_large | 0.629 | 0.649 | 69.6% | 0.627, 0.648, 0.611 |
| v0_no_complaints | boosting_small | 0.627 | 0.632 | 70.5% | 0.577, 0.668, 0.636 |
| v2_timing_with_complaints | logistic_C0.05 | 0.626 | 0.639 | 69.4% | 0.678, 0.643, 0.559 |
| v2_timing_with_complaints | boosting_medium | 0.623 | 0.648 | 64.3% | 0.600, 0.668, 0.603 |
| rule | baseline_newest_recall_or_launch | 0.587 | 0.649 | 60.4% | 0.628, 0.550, 0.584 |
| rule | baseline_recent_recalls | 0.597 | 0.598 | 70.5% | 0.649, 0.608, 0.535 |
| rule | baseline_most_complaints_6m | 0.537 | 0.535 | 57.2% | 0.510, 0.467, 0.634 |

## Every year, judged the same way (for the record, not used to choose)

Each year's model is trained only on cutoffs whose 12-month answers end before that year starts.

"Recalled" is the share of cars that really had a recall within 12 months; "Average score" is what the model's scores averaged. When they differ, a score is not a trustworthy percentage, which is why the dashboard shows tiers and their track record.

| Year | Rows | Recalled | Average score | Model ROC AUC | Best rule ROC AUC | Model top 15% | High | Medium | Low |
|---|---|---|---|---|---|---|---|---|---|
| 2021 | 956 | 54.1% | 76.1% | 0.688 | 0.659 | 76.6% | 77.6% | 63.4% | 39.6% |
| 2022 | 1332 | 46.6% | 75.3% | 0.704 | 0.638 | 74.5% | 72.9% | 55.3% | 32.3% |
| 2023 | 1696 | 46.5% | 52.0% | 0.634 | 0.650 | 62.9% | 63.4% | 50.7% | 38.3% |
| 2024 | 2056 | 31.4% | 46.8% | 0.721 | 0.694 | 65.3% | 64.4% | 36.4% | 17.8% |
| 2025 | 2236 | 46.1% | 39.3% | 0.662 | 0.662 | 59.2% | 59.1% | 59.2% | 33.0% |

## What each tier has meant (share of its cars recalled within 12 months, 2021–2025)

Shown on the dashboard instead of a percentage. Tiers in the right order every year: **no**. Closest call: High vs Medium in 2025, -0.1 percentage points apart.

| Tier | Lowest year | Highest year | Average |
|---|---|---|---|
| High | 59.1% | 77.6% | 67.5% |
| Medium | 36.4% | 63.4% | 53.0% |
| Low | 17.8% | 39.6% | 32.2% |
| All cars | 31.4% | 54.1% | 45.0% |

## The same tiers, by make (2021–2025 pooled)

Tiers are still set among all cars on each date, as on the dashboard; only the counting is split by make. Each cell is the share of that make's cars in that tier that got a recall within 12 months, with the number of car-quarters behind it. The dashboard shows a car's own make's record.

| Make | High | Medium | Low | All | Tiers |
|---|---|---|---|---|---|
| Toyota | 82.3% (141) | 48.5% (414) | 27.4% (835) | 39.3% (1390) | in order |
| Porsche | 81.6% (49) | 49.6% (117) | 18.8% (314) | 32.7% (480) | in order |
| Mercedes-Benz | 73.8% (439) | 52.6% (530) | 35.3% (377) | 54.7% (1346) | in order |
| Lexus | 69.7% (33) | 50.0% (166) | 17.0% (717) | 24.9% (916) | in order |
| BMW | 57.1% (254) | 45.3% (530) | 39.9% (536) | 45.4% (1320) | in order |
| Honda | 56.1% (155) | 52.1% (315) | 65.4% (312) | 58.2% (782) | **not separated** |
| Audi | 49.5% (190) | 57.0% (851) | 30.4% (1001) | 43.2% (2042) | partly separated |

- In 2021–2025, High Audi cars got recalls less often than Medium ones (49% against 57%); Low ones less often still (30%).
- In 2021–2025, the tiers did not separate Honda cars: 58% of them got a recall within 12 months, whatever their tier.

## 2025 exam (2236 car-quarters, 46% had a recall within 12 months)

Looked at during the November 30, 2026 audit, before version 2 was designed; version 2 was chosen on the tuning years only.

| Method | Average precision | ROC AUC | Top-15% precision (per date) |
|---|---|---|---|
| v2_timing:logistic_C1 | 0.584 | 0.667 | 60.7% |
| baseline_newest_recall_or_launch | 0.605 | 0.662 | 64.9% |
| v2_timing_with_complaints:logistic_C1 | 0.568 | 0.636 | 62.2% |
| v0_no_complaints:logistic_C1 | 0.529 | 0.616 | 47.6% |
| v1_with_complaints:logistic_C1 | 0.530 | 0.615 | 46.7% |
| baseline_recent_recalls | 0.528 | 0.583 | 58.9% |
| baseline_most_complaints_6m | 0.481 | 0.513 | 52.4% |

## Differences on the exam (A minus B, 95% interval resampling whole models across years)

- v1_with_complaints vs v0_no_complaints (do complaints help?): ROC AUC -0.001 [-0.007, +0.006], average precision +0.001 [-0.006, +0.009], top-15% precision +1.1% [-2.9%, +5.1%]
- v2_timing_with_complaints vs v2_timing (do complaints help?): ROC AUC -0.031 [-0.060, -0.002], average precision -0.016 [-0.041, +0.011], top-15% precision +2.7% [-3.7%, +9.1%]
- final model vs baseline_newest_recall_or_launch: ROC AUC +0.005 [-0.021, +0.033], average precision -0.021 [-0.048, +0.008], top-15% precision -4.7% [-11.2%, +1.5%]
- final model vs baseline_recent_recalls: ROC AUC +0.084 [+0.043, +0.120], average precision +0.055 [+0.028, +0.083], top-15% precision +0.7% [-5.9%, +7.0%]
- final model vs baseline_most_complaints_6m: ROC AUC +0.154 [+0.095, +0.214], average precision +0.102 [+0.043, +0.161], top-15% precision +7.1% [-4.8%, +18.7%]
- final model vs first design (v0): ROC AUC +0.051 [+0.006, +0.100], average precision +0.054 [+0.010, +0.099], top-15% precision +13.0% [+2.1%, +23.5%]

## What the final model leans on (exam, permutation importance)

| Input | Drop in average precision when shuffled |
|---|---|
| log_age_capped | 0.0267 |
| recalls_12m | 0.0109 |
| model_months_since_last_recall | 0.0098 |
| log_months_since_recall_or_launch | 0.0069 |
| ever_recalled | -0.0006 |
| model_recalls_12m | -0.0046 |

## Complaints and who starts the recall (all labelled years, ROC AUC of complaint rank)

Linked campaigns: {'NHTSA': 19, 'MFR': 525}. 0.5 means no link between complaint volume and a recall in the next 12 months.

| Cutoff year | Rows | Manufacturer recall rows | AUC | NHTSA-started recall rows | AUC |
|---|---|---|---|---|---|
| 2019 | 200 | 92 | 0.52 | 0 | n/a |
| 2020 | 582 | 383 | 0.58 | 12 | 0.75 |
| 2021 | 956 | 517 | 0.47 | 4 | 0.80 |
| 2022 | 1332 | 620 | 0.48 | 1 | 0.88 |
| 2023 | 1696 | 771 | 0.64 | 30 | 0.74 |
| 2024 | 2056 | 596 | 0.62 | 102 | 0.69 |
| 2025 | 2236 | 720 | 0.62 | 446 | 0.39 |

## Is the recall about the part owners complained about most?

Car-quarters with at least 10 complaints in the past year that were followed by a recall within 12 months: 752. The recall involved the top complaint part in **18%** of them. If complaints said nothing about the part (top parts shuffled between cars), the rate would be about 11% (95% of shuffles between 9% and 13%).

## Examples: rated High in the exam, then recalled for the part owners complained about

| Car | Rated on | Complaints, last 3 months (3 before) | Top complaint part | Recall of that part |
|---|---|---|---|---|
| TOYOTA|TUNDRA|2024 | 2025-04-01 | 40 (14) | ENGINE (31%) | 2025-11-06 (25V767000) |
| HONDA|ACCORD|2023 | 2025-01-01 | 26 (13) | ELECTRICAL SYSTEM (36%) | 2025-11-13 (25V785000) |
| HONDA|PILOT|2025 | 2025-01-01 | 11 (7) | ELECTRICAL SYSTEM (32%) | 2025-01-23 (25V031000) |
| TOYOTA|TUNDRA|2023 | 2025-04-01 | 30 (22) | ENGINE (37%) | 2025-11-06 (25V767000) |
| TOYOTA|COROLLA|2023 | 2025-01-01 | 9 (8) | ELECTRICAL SYSTEM (26%) | 2025-09-11 (25V595000) |
