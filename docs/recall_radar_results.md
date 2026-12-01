# Recall Radar results

Written by `python -m src.ml.train` from `models/recall_radar/metrics.json`. Do not edit by hand.

Question: will a car (make + model + model year) get a new recall in the next 12 months?
Model: **v2-logistic_C1-data20261112** (v2_timing / logistic_C1). Data end: 2026-11-12.

## Model choice (tuning years 2021, 2022 and 2023 only)

Chosen: **v2_timing:logistic_C1**, average precision 0.666, ROC AUC 0.678. Best simple rule: baseline_recent_recalls (average precision 0.607) and baseline_newest_recall_or_launch (ROC AUC 0.647). Beats the best rule on both: **yes**.

| Input set | Model | Average precision | ROC AUC | Top-15% precision (per date) | Per year |
|---|---|---|---|---|---|
| v2_timing | logistic_C1 | 0.666 | 0.678 | 72.4% | 0.703, 0.677, 0.618 |
| v2_timing | logistic_C0.05 | 0.665 | 0.674 | 72.3% | 0.701, 0.674, 0.619 |
| v2_timing | boosting_large | 0.661 | 0.672 | 73.2% | 0.675, 0.664, 0.644 |
| v0_no_complaints | logistic_C1 | 0.658 | 0.662 | 71.2% | 0.654, 0.684, 0.634 |
| v0_no_complaints | logistic_C0.05 | 0.656 | 0.661 | 70.6% | 0.662, 0.668, 0.638 |
| v2_timing | boosting_medium | 0.653 | 0.661 | 70.9% | 0.641, 0.666, 0.653 |
| v2_timing | boosting_small | 0.653 | 0.660 | 72.7% | 0.628, 0.670, 0.661 |
| v1_with_complaints | logistic_C1 | 0.652 | 0.659 | 72.5% | 0.656, 0.667, 0.634 |
| v2_timing_with_complaints | logistic_C1 | 0.650 | 0.656 | 71.3% | 0.702, 0.652, 0.596 |
| v0_no_complaints | boosting_medium | 0.648 | 0.649 | 72.9% | 0.644, 0.651, 0.648 |
| v1_with_complaints | logistic_C0.05 | 0.646 | 0.650 | 69.9% | 0.647, 0.655, 0.637 |
| v2_timing_with_complaints | boosting_small | 0.645 | 0.654 | 71.5% | 0.634, 0.670, 0.632 |
| v2_timing_with_complaints | logistic_C0.05 | 0.640 | 0.643 | 70.6% | 0.677, 0.648, 0.595 |
| v2_timing_with_complaints | boosting_large | 0.638 | 0.649 | 69.9% | 0.657, 0.639, 0.620 |
| v1_with_complaints | boosting_small | 0.638 | 0.630 | 72.5% | 0.571, 0.692, 0.650 |
| v0_no_complaints | boosting_large | 0.638 | 0.650 | 70.2% | 0.651, 0.621, 0.641 |
| v1_with_complaints | boosting_medium | 0.636 | 0.643 | 72.4% | 0.643, 0.645, 0.619 |
| v1_with_complaints | boosting_large | 0.635 | 0.648 | 70.0% | 0.633, 0.644, 0.627 |
| v0_no_complaints | boosting_small | 0.631 | 0.629 | 70.0% | 0.572, 0.675, 0.646 |
| v2_timing_with_complaints | boosting_medium | 0.627 | 0.645 | 66.6% | 0.601, 0.659, 0.623 |
| rule | baseline_newest_recall_or_launch | 0.593 | 0.647 | 60.7% | 0.627, 0.552, 0.601 |
| rule | baseline_recent_recalls | 0.607 | 0.597 | 71.3% | 0.650, 0.610, 0.561 |
| rule | baseline_most_complaints_6m | 0.548 | 0.535 | 58.3% | 0.514, 0.482, 0.647 |

## Every year, judged the same way (for the record, not used to choose)

Each year's model is trained only on cutoffs whose 12-month answers end before that year starts.

"Recalled" is the share of cars that really had a recall within 12 months; "Average score" is what the model's scores averaged. When they differ, a score is not a trustworthy percentage, which is why the dashboard shows tiers and their track record.

| Year | Rows | Recalled | Average score | Model ROC AUC | Best rule ROC AUC | Model top 15% | High | Medium | Low |
|---|---|---|---|---|---|---|---|---|---|
| 2021 | 956 | 54.3% | 75.6% | 0.688 | 0.656 | 75.8% | 77.3% | 64.1% | 39.4% |
| 2022 | 1332 | 47.0% | 75.0% | 0.704 | 0.636 | 74.6% | 72.5% | 58.1% | 31.2% |
| 2023 | 1696 | 48.8% | 52.1% | 0.641 | 0.649 | 66.8% | 66.9% | 53.6% | 39.7% |
| 2024 | 2056 | 32.3% | 47.7% | 0.724 | 0.691 | 65.9% | 64.8% | 37.7% | 18.6% |
| 2025 | 2236 | 46.4% | 40.8% | 0.663 | 0.671 | 61.0% | 60.5% | 59.0% | 33.3% |

## What each tier has meant (share of its cars recalled within 12 months, 2021–2025)

Shown on the dashboard instead of a percentage. Tiers in the right order every year: **yes**. Closest call: High vs Medium in 2025, 1.4 percentage points apart.

| Tier | Lowest year | Highest year | Average |
|---|---|---|---|
| High | 60.5% | 77.3% | 68.4% |
| Medium | 37.7% | 64.1% | 54.5% |
| Low | 18.6% | 39.7% | 32.5% |
| All cars | 32.3% | 54.3% | 45.8% |

## The same tiers, by make (2021–2025 pooled)

Tiers are still set among all cars on each date, as on the dashboard; only the counting is split by make. Each cell is the share of that make's cars in that tier that got a recall within 12 months, with the number of car-quarters behind it. The dashboard shows a car's own make's record.

| Make | High | Medium | Low | All | Tiers |
|---|---|---|---|---|---|
| Toyota | 81.3% (139) | 51.7% (410) | 27.5% (841) | 40.0% (1390) | in order |
| Porsche | 76.9% (52) | 54.5% (134) | 28.2% (294) | 40.8% (480) | in order |
| Mercedes-Benz | 73.8% (443) | 53.0% (526) | 35.3% (377) | 54.9% (1346) | in order |
| Lexus | 66.7% (30) | 50.6% (156) | 17.7% (730) | 24.9% (916) | in order |
| Audi | 58.2% (208) | 57.7% (846) | 29.7% (988) | 44.2% (2042) | partly separated |
| BMW | 57.4% (251) | 46.8% (511) | 38.7% (558) | 45.4% (1320) | in order |
| Honda | 57.0% (149) | 53.6% (315) | 63.2% (318) | 58.2% (782) | **not separated** |

- In 2021–2025, High and Medium Audi cars got recalls about equally often (58% and 58%); Low ones less often (30%).
- In 2021–2025, the tiers did not separate Honda cars: 58% of them got a recall within 12 months, whatever their tier.

## 2025 exam (2236 car-quarters, 46% had a recall within 12 months)

Looked at during the November 30, 2026 audit, before version 2 was designed; version 2 was chosen on the tuning years only.

| Method | Average precision | ROC AUC | Top-15% precision (per date) |
|---|---|---|---|
| baseline_newest_recall_or_launch | 0.615 | 0.671 | 65.5% |
| v2_timing:logistic_C1 | 0.592 | 0.668 | 60.7% |
| v2_timing_with_complaints:logistic_C1 | 0.575 | 0.638 | 62.5% |
| v0_no_complaints:logistic_C1 | 0.537 | 0.621 | 47.3% |
| v1_with_complaints:logistic_C1 | 0.538 | 0.621 | 48.2% |
| baseline_recent_recalls | 0.538 | 0.588 | 60.4% |
| baseline_most_complaints_6m | 0.484 | 0.514 | 52.7% |

## Differences on the exam (A minus B, 95% interval resampling whole models across years)

- v1_with_complaints vs v0_no_complaints (do complaints help?): ROC AUC -0.001 [-0.007, +0.006], average precision +0.001 [-0.006, +0.008], top-15% precision +1.6% [-1.8%, +5.1%]
- v2_timing_with_complaints vs v2_timing (do complaints help?): ROC AUC -0.030 [-0.059, -0.000], average precision -0.018 [-0.043, +0.010], top-15% precision +1.5% [-4.9%, +8.0%]
- final model vs baseline_newest_recall_or_launch: ROC AUC -0.003 [-0.030, +0.025], average precision -0.022 [-0.049, +0.007], top-15% precision -3.7% [-10.1%, +2.1%]
- final model vs baseline_recent_recalls: ROC AUC +0.080 [+0.037, +0.118], average precision +0.053 [+0.027, +0.080], top-15% precision +1.3% [-4.3%, +7.4%]
- final model vs baseline_most_complaints_6m: ROC AUC +0.154 [+0.094, +0.216], average precision +0.108 [+0.046, +0.168], top-15% precision +9.1% [-3.1%, +20.1%]
- final model vs first design (v0): ROC AUC +0.047 [+0.003, +0.096], average precision +0.055 [+0.013, +0.100], top-15% precision +14.3% [+4.6%, +24.4%]

## What the final model leans on (exam, permutation importance)

| Input | Drop in average precision when shuffled |
|---|---|
| log_age_capped | 0.0259 |
| recalls_12m | 0.0162 |
| model_months_since_last_recall | 0.0100 |
| log_months_since_recall_or_launch | 0.0075 |
| ever_recalled | -0.0002 |
| model_recalls_12m | -0.0041 |

## Complaints and who starts the recall (all labelled years, ROC AUC of complaint rank)

Linked campaigns: {'MFR': 543, 'NHTSA': 19}. 0.5 means no link between complaint volume and a recall in the next 12 months.

| Cutoff year | Rows | Manufacturer recall rows | AUC | NHTSA-started recall rows | AUC |
|---|---|---|---|---|---|
| 2019 | 200 | 93 | 0.53 | 0 | n/a |
| 2020 | 582 | 385 | 0.58 | 12 | 0.74 |
| 2021 | 956 | 519 | 0.47 | 4 | 0.80 |
| 2022 | 1332 | 625 | 0.49 | 1 | 0.88 |
| 2023 | 1696 | 809 | 0.63 | 30 | 0.74 |
| 2024 | 2056 | 615 | 0.61 | 102 | 0.67 |
| 2025 | 2236 | 740 | 0.61 | 446 | 0.40 |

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
