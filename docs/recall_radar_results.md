# Recall Radar results

Written by `python -m src.ml.train` from `models/recall_radar/metrics.json`. Do not edit by hand.

Question: will a car (make + model + model year) get a new recall in the next 12 months?
Data end: 2026-11-12. Exam: cutoffs in 2025 (2236 car-quarters, 45% had a recall within 12 months).

## Exam results (2025, never used to choose anything)

| Method | Average precision | ROC AUC | Precision in top 15% | Recalls caught in top 15% |
|---|---|---|---|---|
| baseline_most_complaints_6m | 0.477 | 0.525 | 52.5% | 17.5% |
| baseline_recent_recalls | 0.532 | 0.594 | 57.0% | 18.9% |
| v0_no_complaints:logistic_C1 | 0.554 | 0.651 | 51.3% | 17.1% |
| v1_with_complaints:logistic_C1 | 0.553 | 0.650 | 54.9% | 18.2% |

Random guessing would score about 0.451 average precision and 45% precision in the top 15%.

## Differences on the exam (A minus B, 95% interval by resampling cars)

- v1 vs v0: average precision -0.000 [-0.007, +0.006], ROC AUC -0.001 [-0.006, +0.004], top-15% precision +2.8% [+0.3%, +5.4%]
- final model vs baseline_most_complaints_6m: average precision +0.073 [+0.032, +0.118], ROC AUC +0.124 [+0.080, +0.172], top-15% precision -1.6% [-10.8%, +8.7%]
- final model vs baseline_recent_recalls: average precision +0.020 [-0.017, +0.059], ROC AUC +0.056 [+0.015, +0.099], top-15% precision -6.5% [-14.3%, +1.5%]

## What the final model leans on (exam, permutation importance, top 10)

| Input | Drop in average precision when shuffled |
|---|---|
| age_months | 0.0616 |
| is_hybrid | 0.0419 |
| body_type=pickup | 0.0064 |
| make=AUDI | 0.0061 |
| body_type=car | 0.0060 |
| body_type=two_seater | 0.0058 |
| recalls_12m | 0.0050 |
| body_type=suv | 0.0040 |
| body_type=van | 0.0038 |
| n_variants | 0.0022 |

## Complaints and who starts the recall (all labelled years, ROC AUC of complaint rank)

Linked campaigns: {'MFR': 530, 'NHTSA': 19}. 0.5 means no link between complaint volume and a recall in the next 12 months.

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

## Model choice (average over the 2021, 2022 and 2023 check years)

| Feature set | Model | Average precision | ROC AUC | Per year |
|---|---|---|---|---|
| v0_no_complaints | logistic_C0.05 | 0.639 | 0.662 | 0.641, 0.658, 0.616 |
| v0_no_complaints | logistic_C1 | 0.641 | 0.661 | 0.638, 0.674, 0.612 |
| v0_no_complaints | boosting_small | 0.628 | 0.645 | 0.569, 0.676, 0.640 |
| v0_no_complaints | boosting_medium | 0.636 | 0.652 | 0.635, 0.647, 0.626 |
| v0_no_complaints | boosting_large | 0.637 | 0.658 | 0.650, 0.635, 0.627 |
| v1_with_complaints | logistic_C0.05 | 0.629 | 0.652 | 0.628, 0.645, 0.613 |
| v1_with_complaints | logistic_C1 | 0.636 | 0.660 | 0.641, 0.659, 0.609 |
| v1_with_complaints | boosting_small | 0.624 | 0.649 | 0.564, 0.665, 0.642 |
| v1_with_complaints | boosting_medium | 0.625 | 0.655 | 0.627, 0.649, 0.600 |
| v1_with_complaints | boosting_large | 0.626 | 0.653 | 0.630, 0.642, 0.605 |

Chosen for scoring: **v0_no_complaints / logistic_C1**

## Examples: rated High in the exam, then recalled for the part owners complained about

| Car | Rated on | Complaints, last 3 months (3 before) | Top complaint part | Recall of that part |
|---|---|---|---|---|
| TOYOTA|TUNDRA|2024 | 2025-04-01 | 40 (14) | ENGINE (31%) | 2025-11-06 (25V767000) |
| BMW|X5|2024 | 2025-10-01 | 19 (9) | ELECTRONIC STABILITY CONTROL (ESC) (51%) | 2026-07-01 (26V422000) |
| HONDA|ACCORD|2023 | 2025-01-01 | 26 (13) | ELECTRICAL SYSTEM (36%) | 2025-11-13 (25V785000) |
| HONDA|PILOT|2025 | 2025-01-01 | 11 (7) | ELECTRICAL SYSTEM (32%) | 2025-01-23 (25V031000) |
| TOYOTA|TUNDRA|2023 | 2025-04-01 | 30 (22) | ENGINE (37%) | 2025-11-06 (25V767000) |
