# Recall Radar stress tests

Written by `python -m src.ml.stress_tests`. Do not edit by hand. Each test asks a question whose answer could have been "no"; this page reports what came out, good or bad.

## 1. Does the model use information from the future?

Every recall and complaint on or after a date was deleted, and the inputs rebuilt. Inputs for dates before the deletion must not change.

| Deleted from | Rows checked | Inputs that changed |
|---|---|---|
| 2021-01-01 | 973 | none |
| 2023-07-01 | 4297 | none |
| 2025-04-01 | 7940 | none |

## 2. Were cars added to recall campaigns later?

NHTSA's file records the date each row was added (DATEA). If a model year were added to a campaign months after its report date, the model would see that recall too early.

- Records checked: 37,941 from 562 campaigns (NHTSA's file keeps several records per campaign, model and year; `recalls_flat.csv` collapses them into one row each)
- Latest a row was added after its report date: 5 days
- Rows added more than 30 days after the report date: 0
- Campaigns whose rows were added on different dates: 0

The file can't show history that NHTSA may have overwritten, but it shows no late additions.

## 3. What if recalls became known 30 days late?

Inputs only see a recall 30 days after its report date (answers unchanged). In NHTSA's file, rows are added within a few days of the report date (test 2), so this is a harsher delay than reality.

| Year | ROC AUC | With the delay | Change |
|---|---|---|---|
| 2021 | 0.688 | 0.680 | -0.008 |
| 2022 | 0.704 | 0.704 | -0.001 |
| 2023 | 0.641 | 0.617 | -0.024 |
| 2024 | 0.724 | 0.711 | -0.012 |
| 2025 | 0.663 | 0.630 | -0.033 |

## 4. Does it work for every make?

ROC AUC within each make over the 2021–2025 backtests (each year's model trained only on earlier data), with every score turned into its rank among the cars of the same date, as the dashboard ranks. 0.5 means no better than chance. The interval is for model minus the "newest recall or launch" rule, resampling whole models. The last column is a model trained without that make at all.

| Make | Models | Rows | Recalled | Model | Rule | Model minus rule (95%) | Trained without this make |
|---|---|---|---|---|---|---|---|
| Audi | 26 | 2042 | 44% | 0.70 | 0.66 | +0.02 to +0.06 | 0.70 |
| BMW | 15 | 1320 | 45% | 0.59 | 0.61 | -0.07 to +0.02 | 0.57 |
| Honda | 10 | 782 | 58% | 0.45 | 0.45 | -0.04 to +0.04 | 0.47 |
| Lexus | 12 | 916 | 25% | 0.71 | 0.71 | -0.04 to +0.05 | 0.70 |
| Mercedes-Benz | 18 | 1346 | 55% | 0.69 | 0.61 | +0.03 to +0.12 | 0.61 |
| Porsche | 7 | 480 | 41% | 0.74 | 0.72 | -0.04 to +0.10 | 0.76 |
| Toyota | 22 | 1390 | 40% | 0.70 | 0.71 | -0.05 to +0.02 | 0.68 |
| All makes | 110 | 8276 | 44% | 0.68 | 0.66 |  | 0.64 |

## 5. Do the tiers stay in order with other cut points?

| High | Medium down to | High > Medium > Low every year | Smallest High–Medium gap |
|---|---|---|---|
| top 10% | 50% | yes | +5.4 points |
| top 15% | 50% | yes | +1.4 points |
| top 20% | 50% | yes | +4.3 points |
| top 25% | 50% | yes | +5.7 points |
| top 15% | 40% | **no** | -5.2 points |
| top 15% | 60% | yes | +5.8 points |

Five equal groups, share recalled from the riskiest fifth to the safest:

- 2021: 76%, 66%, 60%, 43%, 27%
- 2022: 71%, 64%, 43%, 32%, 25%
- 2023: 64%, 60%, 45%, 46%, 28% (not steadily falling)
- 2024: 60%, 42%, 26%, 22%, 11%
- 2025: 62%, 66%, 41%, 40%, 24% (not steadily falling)

## 6. Do today's tiers change when the training data changes a little?

| Change | Cars changing tier (of 559) | High ↔ Low jumps |
|---|---|---|
| Train without the last 1 quarter(s) | 12 | 0 |
| Train without the last 2 quarter(s) | 13 | 0 |
| Train without the last 4 quarter(s) | 17 | 0 |

50 refits on resampled models: 92% of cars kept the same tier in at least 90% of refits (96% in at least 70%); High ↔ Low jumps across all refits: 0.

## 7. Safety checks

- Scoring stops if every car gets the same score: yes
- Scoring stops if 200 cars tie at the top: yes
- Normal scores are allowed through: yes
- Cars whose complaints were never downloaded (signals left blank, not 0): 67
- Duplicate recall links: 0; duplicate complaints: 0
