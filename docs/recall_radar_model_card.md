# Recall Radar: model card

Owner: Shahad. Model version `v0-logistic_C1-data20261112`. All numbers below come from
`models/recall_radar/metrics.json`, and the full tables are in `docs/recall_radar_results.md`.

## What it does

Recall Radar answers one question for each car (make + EPA base model + model year,
e.g. `HONDA|CR-V|2023`):

> How likely is this car to get a new recall in the next 12 months?

It gives a score from 0 to 1. The dashboard turns that into a level that compares
cars with each other on the same date: **High** (top 15% of scores), **Medium**
(next 35%) and **Low** (the remaining 50%). It's an early-warning signal, not a
verdict: a recall means a problem gets fixed for free, and many recalls can't be
predicted from public data at all (see "Limits").

## Data

| Source | What it gives the model | Coverage |
|---|---|---|
| EPA (`vehicles_clean.csv`) | The 559 cars, their class, number of versions, hybrid or not | 7 makes, model years 2020–2025, gasoline and hybrid |
| NHTSA bulk recall file (`recalls_flat.csv`) | When each car was recalled, and who started the recall | 549 of 748 campaigns linked to a car; the rest are EVs, plug-in hybrids, motorcycles and vans that aren't in the EPA data |
| NHTSA complaints API (`complaints_clean.csv`) | Owner complaints: date, part, crash, fire, injuries | 27,476 of 30,370 complaints linked to a car (90%) |

Recall and complaint names are linked to cars with the same rules the database
loaders use, plus two clean-ups: NHTSA's `redundant` prefix is removed, and the
reviewed alias file `data/reference/model_aliases.csv` fixes six names. Names that
match no car are saved in `data/ml/unmatched_nhtsa_names.csv` for review.

The bulk recall file replaced the per-car recall API for the labels. The API only
finds a recall when the model name is spelled the way the recall was filed, so whole
groups of cars looked recall-free (0 of 30 Audi models for 2022, 0 of 14 Lexus models
for 2023). The bulk file contains 487 of the 490 campaigns the API found (the other 3
are equipment recalls, left out on purpose), plus 261 more.

## How a training row is built

One row = one car on one quarterly cutoff date (Jan 1, Apr 1, Jul 1, Oct 1), starting
when the model year goes on sale (July 1 of the year before). That gives 9,058 rows
from July 2019 to October 2025.

- **Features** use only events dated **before** the cutoff.
- **The label** is 1 if a recall arrives **on or after** the cutoff and within 12 months.
- A cutoff gets a label only if those 12 months are over by the data end date
  (November 12, 2026).

`tests/test_ml_features.py` checks these rules, including a test that adding future
events changes no feature.

| Group | Features |
|---|---|
| Car | age in months, number of EPA versions, hybrid or not, make, body type |
| Recall history | recalls so far, recalls in the last 12 months, ever recalled, months since the last recall (or since launch) |
| Complaints | complaint volume in the last 3 and 12 months (as a rank among all cars on the same date), trend (last 3 months vs the 3 before), share of complaints with a crash or an injury, any fire, number of parts complained about (rank), share of the top part |

Complaint volume is a rank rather than a raw count because complaint numbers grow over
time. With more cars on the road, 50 complaints means something different in 2020 than
in 2025.

## How it was tested

Rows are split by time, never at random:

| Step | Cutoffs | Used for |
|---|---|---|
| Choosing the model | checks on 2021, 2022 and 2023, each trained only on earlier rows | picking the feature set and settings (average of the three years) |
| Exam training | up to October 2023 | refitting the chosen settings |
| Exam | 2025 | reporting results once |
| Final model | all labelled rows | scoring today's cars |

Each label looks 12 months ahead, so every training period ends at least 12 months
before the period it's judged on, and the code refuses any split where they overlap.
The 2024 cutoffs are left out of the exam training for the same reason.

Candidates were two simple rules (rank by complaints in the last 6 months, rank by
recent recalls), logistic regression and gradient boosting, each with and without the
complaint features. Logistic regression without complaints scored best on the three
check years, so it's the model that scores today's cars.

## Results (exam: 2,236 car-quarters in 2025, 45% had a recall within 12 months)

| Method | Average precision | ROC AUC | Precision in the top 15% |
|---|---|---|---|
| Rule: most complaints in 6 months | 0.477 | 0.525 | 52.5% |
| Rule: most recent recalls | 0.532 | 0.594 | 57.0% |
| Model without complaints (final) | 0.554 | 0.651 | 51.3% |
| Model with complaints | 0.553 | 0.650 | 54.9% |

Random guessing would score about 0.451 average precision and 45% in the top 15%.

What this means, honestly:

1. **The model ranks cars better than either rule overall, but not at the very top.**
   Against the stronger rule (recent recalls), ROC AUC is 0.056 higher (95% interval
   +0.015 to +0.099). In the top 15%, though, the rule did as well or better
   (−6.5 points, interval −14.3 to +1.5). So the score is most useful for sorting all
   cars, and "High" should be read as "among the most likely," not "almost certain."
2. **Complaints did not improve the overall score.** Version 1 minus version 0:
   average precision −0.000 (95% interval −0.007 to +0.006). That held on all three
   check years too. With complaints, precision in the top 15% was 2.8 points higher
   (interval +0.3 to +5.4), a small gain at the very top only.
3. **A likely reason: 530 of the 549 linked recall campaigns (97%) were started by the
   manufacturer** (the recall file's INFLUENCED_BY field). Complaint volume is only
   weakly linked to those (ROC AUC 0.48–0.64 by year).
4. **Where complaints do line up: recalls started by NHTSA's investigators.** For those
   19 campaigns, complaint volume ranked the affected cars higher in each year from 2020
   to 2024 (ROC AUC 0.69–0.88), although some years have only 1 to 4 such rows. The
   2025 cutoffs reversed this (0.40), because a few broad NHTSA-influenced campaigns
   covered many cars at once (one Audi campaign alone covers 71 of the 559 cars). With so few campaigns, this is a finding to
   report, not something to model on its own.
5. **Complaints point at the part.** Take car-quarters with at least 10 complaints in the
   past year that were followed by a recall: the recall involved the part owners
   complained about most in 18% of cases, against 11% if the parts were shuffled
   between cars (1.7 times chance; 95% of shuffles fell between 9% and 13%).
6. **What the final model leans on most:** car age (newer cars get more recalls, which
   points to launch problems), being a hybrid, and how recently the car was last
   recalled.

### An example from the exam

On April 1, 2025, the 2024 Toyota Tundra was rated High. Engine complaints were rising
(40 in the previous 3 months against 14 in the 3 before; 31% of its complaints were
about the engine). On November 6, 2025, Toyota recalled 2022–2024 Tundras with the V35A
engine, because debris left from manufacturing could make the main bearings fail
(campaign 25V767000). More cases are listed in
`docs/recall_radar_results.md`.

## Development history

The first version (boosting models, raw complaint counts, one check year) scored
**below** the simple "recent recalls" rule on the 2025 exam: ROC AUC 0.606 without
complaints and 0.593 with them. Looking at the years before 2025, we found that
complaint counts drift upward over time and that their link to recalls changes from
year to year. So we made three changes:

- complaint volume became a rank among cars on the same date
- boosting models were held to directions recalls should only move in (for example,
  more complaints never lowers the risk)
- the model is chosen on three check years instead of one

The 2025 results were seen once before these changes. They were not used to pick
features or settings, but a reader should know the exam wasn't completely untouched.

## Limits

- **Popularity.** Popular cars get more complaints because more people own them. There
  are no sales numbers, so the rank, the trend and the top-part share stand in for this.
- **Car families, not individual cars.** Recalls are matched by model name, not VIN.
  A family like `BMW|3 SERIES|2021` groups many trims, so it gets a recall more often
  than a single trim would.
- **Scope.** 7 makes, model years 2020–2025, and gasoline and hybrid cars only. EVs and
  plug-in hybrids aren't in the EPA data used here.
- **Broad campaigns.** One campaign can cover dozens of models at once (for example,
  software recalls across a whole brand). Car-level signals can't anticipate those.
- **Dates.** For 40 campaigns, the API and the bulk file disagree on the report date by
  exactly 1 day. The bulk file's date is used.
- **Relative levels.** High, Medium and Low compare cars on the same date. They aren't
  calibrated probabilities to quote on their own.

## How to run

```bash
python -m src.ingest_nhtsa_recalls_flat   # recall labels (bulk file)
python -m src.ml.features                 # data/ml/recall_features.parquet
python -m src.ml.train                    # models/recall_radar/, docs/recall_radar_results.md
python -m src.ml.score                    # data/ml/recall_risk_scores.csv
python -m src.ml.score --to-db            # also saves scores in autoatlas.recall_risk_scores
python -m pytest tests/test_ml_features.py tests/test_ml_train.py -v
```

Training takes about 15 seconds on a laptop. The same inputs always give the same
numbers: seeds are fixed, and ties and shuffles are sorted first.

## How the dashboard should use it

- Show the **level** (High / Medium / Low) and the date it was computed (`as_of_date`).
- Under "what to watch," show the car's own signals from `recall_risk_scores.csv`: the
  top complaint part and its share, whether complaints are rising, and recalls in the
  last 12 months. These come straight from the data and don't depend on the model.
- Suggested wording: "Recall Radar compares this car's recent recall history and
  age with other cars. High means it's in the top 15% for recall likelihood in the
  next 12 months. It's an early warning, not a guarantee."
