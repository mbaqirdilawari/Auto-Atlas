# Recall Radar: model card

Owner: Shahad. Model version `v2-logistic_C1-data20261112`. Every number below comes from
`models/recall_radar/metrics.json`. The full tables are in `docs/recall_radar_results.md`,
which `python -m src.ml.train` rewrites on every run.

## What it does

Recall Radar answers one question for each car (make + EPA base model + model year,
e.g. `HONDA|CR-V|2023`):

> Is this car more or less likely than other cars to get a new recall in the next 12 months?

Users see a **tier**, which compares cars with each other on the same date:

- **High:** the top 15%
- **Medium:** the next 35%
- **Low:** the remaining 50%

Next to the tier they see its **track record**: how often cars in that tier really got
a recall within 12 months in past years. They do **not** see the score as a percentage,
because the scores are not reliable percentages (see "Results", point 3).

It's an early-warning signal, not a verdict. A recall means a problem gets fixed for
free, and many recalls can't be predicted from public data at all (see "Limits").

## Data

| Source | What it gives the model | Coverage |
|---|---|---|
| EPA (`vehicles_clean.csv`) | The 559 cars and their model years | 7 makes, model years 2020–2025, gasoline and hybrid |
| NHTSA bulk recall file (`recalls_flat.csv`) | When each car was recalled, and who started the recall | 549 of 748 campaigns linked to a car; the rest are EVs, plug-in hybrids, motorcycles and vans that aren't in the EPA data |
| NHTSA complaints API (`complaints_clean.csv`) | Owner complaints: date, part, crash, fire, injuries. Shown on the dashboard as "what to watch"; tested as model inputs but not used (see "Results", point 5) | 27,476 of 30,370 complaints linked to a car (90%) |

Recall and complaint names are linked to cars with the same rules the database loaders
use, plus two clean-ups:
- NHTSA's `redundant` prefix is removed.
- The reviewed alias file `data/reference/model_aliases.csv` fixes six names.

Names that match no car are saved in `data/ml/unmatched_nhtsa_names.csv` for review.

The bulk recall file replaced the per-car recall API for the labels. The API only finds
a recall when the model name is spelled the way the recall was filed. Because of that,
whole groups of cars looked recall-free: 0 of 30 Audi models for 2022, and 0 of 14 Lexus
models for 2023. The bulk file contains 487 of the 490 campaigns the API found, plus 261
more. The other 3 are equipment recalls, left out on purpose.

## How a training row is built

One row = one car on one quarterly cutoff date (Jan 1, Apr 1, Jul 1, Oct 1). Rows start
when the model year goes on sale (July 1 of the year before). That gives 9,058 rows from
July 2019 to October 2025, and 4,037 of them (45%) had a recall within 12 months.

- **Inputs** use only events dated **before** the cutoff.
- **The answer** is 1 if a recall arrives **on or after** the cutoff and within 12 months.
- A cutoff gets an answer only if those 12 months are over by the data end date
  (November 12, 2026).

`tests/test_ml_features.py` checks these rules. One of its tests confirms that adding
future events changes no input.

## What the final model uses

A logistic regression on six inputs, all about timing:

| Input | Meaning | Effect on the tier |
|---|---|---|
| `log_age_capped` | The car's age in months since it went on sale, capped at 48 | Newer cars rank higher (the strongest input) |
| `recalls_12m` | This car's recalls in the last 12 months | More recent recalls rank higher |
| `model_months_since_last_recall` | Months since the same model in **any** model year was last recalled (capped at 60) | A recent recall of a sister model year ranks higher |
| `log_months_since_recall_or_launch` | Months since this car's last recall, or since it went on sale if it never had one | More recent ranks higher |
| `ever_recalled` | Whether this car was ever recalled | Very small |
| `model_recalls_12m` | Recalls of the same model in other model years, last 12 months | Very small |

Two of the inputs use a log scale: going from 1 to 6 months matters more than going
from 37 to 42. Age is capped at 4 years because the age effect flattens out after that.
Checking a sister model year matters because one campaign often covers several model
years of the same model.

The earlier versions also used the make, body type, hybrid or not, number of EPA
versions and total recalls so far, with age and months on a plain scale. The timing
set without them scored better on the tuning years (average precision 0.661 against
0.641), so version 2 doesn't use them.

## How it was chosen and tested

Rows are split by time, never at random:

| Step | Cutoffs | Used for |
|---|---|---|
| Tuning | Checks on 2021, 2022 and 2023, each trained only on earlier rows | Choosing the inputs and model (average of the three years) |
| Gate | The same three years | The model must beat the best simple rule, or nothing is saved |
| Yearly backtests | Each year from 2021 to 2025, trained only on earlier rows | The record, and the tiers' track record. Not used to choose anything |
| Exam | Trained up to October 2023, judged on 2025 | A final check of the chosen design |
| Final model | All 9,058 labelled rows (cutoffs up to October 2025) | Scoring today's cars |

Each answer looks 12 months ahead. So every training period ends at least 12 months
before the period it's judged on, and the code refuses any split where they overlap.

**Candidates:**
- **4 input sets:** the first design, the first design with complaints, the timing set,
  and the timing set with complaints.
- **5 models per set:** 2 logistic regressions and 3 gradient-boosting models. The
  boosting models are held to directions that make sense (for example, a more recent
  recall never lowers the risk).
- **3 simple rules, as baselines:**
  - newest recall or launch (rank cars by how recently they were recalled or went on sale)
  - most recalls in the last 12 months
  - most complaints in the last 6 months

**The gate.** On the tuning years, the chosen model (timing set, logistic regression)
scored average precision 0.661 and ROC AUC 0.687. The best rules scored 0.599 (most
recent recalls) and 0.653 (newest recall or launch). The model beat them on both, so it
was saved. If it hadn't, training would have stopped with an error and saved nothing.

## Results

### Every year, judged the same way

| Year | Recalled | Model ROC AUC | Best rule ROC AUC | High | Medium | Low |
|---|---|---|---|---|---|---|
| 2021 | 52% | 0.695 | 0.660 | 78% | 63% | 36% |
| 2022 | 45% | 0.713 | 0.641 | 73% | 56% | 29% |
| 2023 | 48% | 0.654 | 0.657 | 67% | 53% | 38% |
| 2024 | 32% | 0.733 | 0.702 | 65% | 38% | 18% |
| 2025 | 45% | 0.682 | 0.682 | 61% | 59% | 31% |

How to read the columns:
- **Recalled:** the share of all cars that had a recall within 12 months.
- **High / Medium / Low:** the same share for each tier.
- **Best rule:** the best of the three rules in that year, picked after the fact.

The years 2021–2023 are also the tuning years, so they flatter the model a little.

### The 2025 exam (2,236 car-quarters, 45% had a recall within 12 months)

| Method | Average precision | ROC AUC | Precision in the top 15% |
|---|---|---|---|
| Final design (timing set) | 0.593 | 0.684 | 61.3% |
| Rule: newest recall or launch | 0.612 | 0.682 | 65.2% |
| Rule: most recent recalls | 0.532 | 0.594 | 61.0% |
| Rule: most complaints in 6 months | 0.477 | 0.525 | 52.7% |
| First design (no complaints) | 0.554 | 0.651 | 51.8% |

Random guessing would score about 0.451 average precision and 45% in the top 15%.

### What this means, honestly

1. **The model is about as good as the best simple rule, not clearly better.**
   - **On the 2025 exam,** "newest recall or launch" scored almost the same. Differences,
     model minus rule (95% intervals, resampling whole models):
     - ROC AUC: +0.003 (−0.023 to +0.030)
     - average precision: −0.018 (−0.045 to +0.009)
     - top 15%: −3.1 points (−9.4 to +2.8)

     Every interval includes zero.
   - **Year by year,** the model was ahead of the best rule on both measures in 2021, 2022
     and 2024. In 2023 and 2025, a rule matched or beat it:
     - 2023: the complaints rule had higher average precision, 0.64 against 0.62.
     - 2025: the newest-recall rule had higher average precision, 0.612 against 0.590,
       with equal ROC AUC.

   What the model adds is consistency. It combines a car's own recall timing with its
   age and with recalls of sister model years, and it was never far behind the best rule
   in any year. Which rule is best changes from year to year.
2. **It's clearly better than the first design and than complaint counts.** Against the
   first design on the 2025 exam:
   - average precision: +0.039 (95% interval +0.001 to +0.079)
   - top 15%: +9.9 points (+1.5 to +18.6)
3. **The scores are not percentages.** In the backtests, the model's average score was
   far from the real recall rate:

   | Year | Really recalled | Model's average score |
   |---|---|---|
   | 2021 | 52% | 74% |
   | 2022 | 45% | 73% |
   | 2024 | 32% | 47% |
   | 2025 | 45% | 40% |

   A score of 0.65 would mean different things in different years. So the dashboard
   shows tiers with their track record, not "a 65% chance."
4. **The tiers held their order every year, and this is what they've meant:**

   | Tier | Share of its cars recalled within 12 months, 2021–2025 |
   |---|---|
   | High | 61% to 78% (average 69%) |
   | Medium | 38% to 63% (average 54%) |
   | Low | 18% to 38% (average 30%) |
   | All cars | 32% to 52% (average 44%) |

   The closest call was 2025, when High beat Medium by only 2.3 points. That year, the
   clear split was between Low and the rest. In the two years not used for tuning:
   - 2024: High 65%, Medium 38%, Low 18%
   - 2025: High 61%, Medium 59%, Low 31%
5. **Complaints didn't improve the score, so the final model doesn't use them.**
   - Adding the complaint inputs to the timing set lowered the score on the tuning years
     (average precision 0.647 against 0.661).
   - It also lowered it on the 2025 exam: ROC AUC −0.032 (95% interval −0.062 to −0.002).

   A likely reason: 530 of the 549 linked campaigns (97%) were started by the
   manufacturer (the recall file's INFLUENCED_BY field), and complaint volume is only
   weakly linked to those (ROC AUC 0.48–0.64 by year).

   Complaints line up better with the 19 campaigns started by NHTSA's investigators:
   ROC AUC 0.69–0.88 from 2020 to 2024, though some years have only 1 to 4 such rows.
   2025 reversed this (0.40), because a few broad campaigns covered many cars at once.
   With so few campaigns, this is a finding to report, not something to model.
6. **Complaints still point at the part.** Take the 768 car-quarters that had at least
   10 complaints in the past year and were then recalled. The recall involved the part
   owners complained about most in 18% of them. If the parts were shuffled between cars,
   the rate would be 11% (95% of shuffles fell between 9% and 13%). That's why the
   dashboard shows the top complaint part under "what to watch," separately from the tier.
7. **What the model leans on:**
   - **Most:** car age (newer cars get more recalls, which points to launch problems),
     recalls in the last 12 months, and how recently a sister model year was recalled.
   - **Nothing measurable:** two inputs, "ever recalled" and "sister model years'
     recalls in 12 months." Shuffling them changed average precision by 0.000 and
     −0.004.

### An example from the exam

On April 1, 2025, the exam model rated the 2024 Toyota Tundra High. Its rating came from
its age and its recall timing. Separately, its "what to watch" signals showed rising
engine complaints:
- 40 complaints in the previous 3 months, against 14 in the 3 before
- 31% of its complaints were about the engine

On November 6, 2025, Toyota recalled 2022–2024 Tundras with the V35A engine, because
debris left from manufacturing could make the main bearings fail (campaign 25V767000).
More cases are listed in `docs/recall_radar_results.md`.

## Development history

- **First version:** boosting models, raw complaint counts, one check year. It scored
  **below** the "most recent recalls" rule on the 2025 exam (ROC AUC 0.606).
- **Versions 0 and 1:**
  - complaint volume became a rank among cars on the same date
  - boosting models were held to sensible directions
  - the model was chosen on three check years

  Version 0 beat the two rules it was compared with. An earlier copy of this card said
  it "ranks cars better than either rule overall." That was true only against those two
  rules. An audit on November 30, 2026 added a third, stronger rule ("newest recall or
  launch"), and version 0 lost to it on the 2025 exam: ROC AUC 0.651 against 0.682.
- **Version 2 (this one)** fixed that in three steps:
  1. **Inputs:** age capped at 4 years, log scales for months, and recalls of sister
     model years.
  2. **Fair choice:** the model is chosen on the tuning years only. It must beat the
     strongest simple rule there, or nothing is saved. Every year from 2021 to 2025 is
     reported the same way.
  3. **Honest tiers:** the dashboard shows each tier's track record instead of a
     percentage. Scores are rounded to 3 decimals before ranking, the same precision the
     database stores, so the tiers are the same on any computer and match the dashboard.

**About the 2025 exam.** The audit looked at every year's results, including the 2025
exam, before version 2 was designed. Version 2's settings were chosen on 2021–2023 only.
But its inputs were inspired by the "newest recall or launch" rule, which did well in
those checks. So no year is a perfectly untouched test. The fairest evidence is the
pattern across all five years, not any single number.

## Limits

- **Modest gain over a simple rule.** See "Results", point 1. A one-line rule gets most
  of the way.
- **Relative, not absolute.** Tiers compare cars on the same date. The track record
  comes from five years, and a future year can fall outside those ranges.
- **High and Medium can be close.** In 2025 they were 2.3 points apart.
- **Car families, not individual cars.** Recalls are matched by model name, not VIN.
  A family like `BMW|3 SERIES|2021` groups many trims, so it gets a recall more often
  than a single trim would.
- **Scope.** 7 makes, model years 2020–2025, gasoline and hybrid cars only. EVs and
  plug-in hybrids aren't in the EPA data used here.
- **Broad campaigns.** One campaign can cover dozens of models at once (for example,
  software recalls across a whole brand). Car-level signals can't anticipate those.
- **Complaint coverage for "what to watch."** 77 of the 559 cars have no linked
  complaints. For 67 of them, complaints were never downloaded, because the car's name
  wasn't in the download list. For those cars the dashboard should say "not checked,"
  not "no complaints." Complaint numbers also grow with how popular a car is, and there
  are no sales numbers to adjust for that. This doesn't affect the tier, which uses no
  complaints.
- **Two recall files.** The model's recall history comes from `recalls_flat.csv`. The
  database's recall tables are filled by the team loader from `recalls_clean.csv`. Until
  both use the same file, the recall counts on the dashboard and the model's inputs can
  differ.
- **Dates.** For 40 campaigns, the API and the bulk file disagree on the report date by
  exactly 1 day. The bulk file's date is used.

## How to run

```bash
python -m src.ingest_nhtsa_recalls_flat   # recall answers (bulk file)
python -m src.ml.features                 # data/ml/recall_features.parquet
python -m src.ml.train                    # models/recall_radar/, docs/recall_radar_results.md
python -m src.ml.score                    # data/ml/recall_risk_scores.csv, data/ml/tier_track_record.csv
python -m src.ml.score --to-db            # also saves scores in autoatlas.recall_risk_scores
python -m pytest tests/test_ml_features.py tests/test_ml_train.py tests/test_ml_score.py -v
```

Training takes under a minute on a laptop. The same inputs always give the same numbers:
- seeds are fixed
- ties and shuffles are sorted first
- scores are rounded to 3 decimals before ranking

`tests/test_ml_score.py` includes a database test that checks the dashboard's tier query
against the Python tiers. It runs only when `TEST_DATABASE_URL` points to an empty test
database.

## How the dashboard should use it

- **Show the tier, its track record, and the date.** Suggested wording:

  > **Recall Radar: High.** Compared with other cars on November 12, 2026, this car is
  > in the top 15%. In 2021–2025, 61% to 78% of cars in this tier got a recall within
  > 12 months (all cars: 32% to 52%). It's an early warning based on recall history and
  > age, not a guarantee.

- **Don't show `risk_score` as a percentage.** It's only for ordering cars. To show a
  position, use `share_scored_higher` (e.g. "riskier than 97% of cars on this date").
- **Reading from the database:**
  - `TIERS_SQL` in `src/ml/score.py` turns stored scores into `share_scored_higher` and
    `risk_level`. It uses the same rule the track record was measured with.
  - Use the latest `as_of_date` for the model version.
  - Join the track record from `data/ml/tier_track_record.csv` on `risk_level`.
- **Under "what to watch,"** show the car's own signals from `recall_risk_scores.csv`:
  - the top complaint part and its share
  - whether complaints are rising
  - recalls in the last 12 months

  These come straight from the data and don't depend on the model. Say "not checked"
  when a car has no complaint data (see "Limits").
