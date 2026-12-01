# Recall Radar: model card

Owner: Shahad. Model version `v2.1-logistic_C1-data20261112`. Every number below comes from
`models/recall_radar/metrics.json` and `docs/recall_radar_stress_tests.md`. The full tables are in
`docs/recall_radar_results.md`; `python -m src.ml.train` and `python -m src.ml.stress_tests` rewrite
both reports on every run.

## What it does

Recall Radar answers one question for each car (make + EPA base model + model year,
e.g. `HONDA|CR-V|2023`):

> Is this car more or less likely than other cars to get a new recall in the next 12 months?

Users see a **tier**, which compares cars with each other on the same date:

- **High:** the top 15%
- **Medium:** the next 35%
- **Low:** the remaining 50%

Next to the tier they see its **track record**: how often cars in that tier really got
a recall within 12 months in past years. They also see **their own make's record**,
because the tiers worked much better for some makes than for others (see "Results",
point 5). They do **not** see the score as a percentage, because the scores are not
reliable percentages (point 3).

It's an early-warning signal, not a verdict. A recall means a problem gets fixed for
free, and many recalls can't be predicted from public data at all (see "Limits").

## Data

| Source | What it gives the model | Coverage |
|---|---|---|
| EPA (`vehicles_clean.csv`) | The 559 cars and their model years | 7 makes, model years 2020–2025, gasoline and hybrid |
| NHTSA bulk recall file (`recalls_flat.csv`) | When each car was recalled, and who started the recall | 544 of 748 campaigns linked to a car. The other 204 are EVs, plug-in hybrids, motorcycles and scooters, and Sprinter vans, none of which are in the EPA data |
| NHTSA complaints API (`complaints_clean.csv`) | Owner complaints: date, part, crash, fire, injuries. Shown on the dashboard as "what to watch"; tested as model inputs but not used (see "Results", point 6) | 27,126 of 30,370 complaints linked to a car (89%). 68 cars were never looked up (see "Limits") |

Recall and complaint names are linked to cars by `src/ml/data.py` (`link_names`). The
database loaders call the same function, so every car's recall and complaint counts in the
database equal the model's (`tests/test_load.py` checks this for every car). On top of the
matching rules:
- NHTSA's `redundant` prefix is removed.
- The reviewed alias file `data/reference/model_aliases.csv` fixes eight names. One of
  them links to two cars: NHTSA's "METRIS" covers both of EPA's Metris vans (Cargo and
  Passenger), so a Metris recall counts for both.
- **Plug-in and electric versions are not linked to the gasoline car.** NHTSA files them
  under the gasoline model's name plus a word such as PRIME, PLUG-IN, E-HYBRID, E-TRON,
  ELECTRIC or a standalone "E" ("RAV4 PRIME", "Q8 E-TRON", "A7 E"). The matching rules
  used to give them to the gasoline car, because the name starts the same way. Such a
  name is now left unlinked unless the car's EPA trims include that version (none do:
  the EPA data has gasoline and hybrid trims only). The word list is
  `PLUG_IN_OR_ELECTRIC_WORDS` in `src/ml/data.py`. Gasoline names like "E 350" still
  link to the E-Class.

Names that match no car are saved in `data/ml/unmatched_nhtsa_names.csv` for review. All
186 campaigns unlinked before the plug-in fix were reviewed on December 1, 2026; the fix
unlinked 18 more (28 recall names, all plug-in or electric).

The bulk recall file replaced the per-car recall API for the labels. The API only finds
a recall when the model name is spelled the way the recall was filed. Because of that,
whole groups of cars looked recall-free: 0 of 30 Audi models for 2022, and 0 of 14 Lexus
models for 2023. The bulk file contains 487 of the 490 campaigns the API found, plus 261
more. The other 3 are equipment recalls, left out on purpose.

## How a training row is built

One row = one car on one quarterly cutoff date (Jan 1, Apr 1, Jul 1, Oct 1). Rows start
when the model year goes on sale (July 1 of the year before). That gives 9,058 rows from
July 2019 to October 2025, and 4,079 of them (45%) had a recall within 12 months.

- **Inputs** use only events dated **before** the cutoff.
- **The answer** is 1 if a recall arrives **on or after** the cutoff and within 12 months.
- A cutoff gets an answer only if those 12 months are over by the data end date
  (November 12, 2026).

`tests/test_ml_features.py` checks these rules on small examples, and stress test 1
checks them on the real data (see "Stress tests").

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
set without them scored slightly better on the tuning years (average precision 0.655
against 0.654), so version 2 doesn't use them.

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

**Simpler model first.** Within each input set, a boosting model replaces the logistic
regression only if it is clearly better: the bootstrap 95% interval for its advantage in
average precision on the tuning years must exclude 0. Otherwise the logistic regression
stays. The advantage is measured the way the model is chosen: each tuning year's average
precision, averaged over the three years, with whole models resampled
(`choose_model` in `src/ml/train.py`).

**This rule was added after the December 1, 2026 retrain, and changed once that day.**
- After the plug-in matching fix, the highest tuning score went to a boosting model
  (timing set, `boosting_large`), ahead of the logistic regression by **0.002** average
  precision (0.657 against 0.655). Without a rule, it would have replaced the logistic
  regression.
- The first version of the rule bootstrapped average precision on all three tuning years'
  rows pooled together. That favoured boosting by **+0.018 (95% interval +0.001 to
  +0.036)**, so boosting would still have won.
- Pooling rewards a model for telling the years apart (their recall rates differ). Neither
  the model choice nor the dashboard does that: the choice averages the years, and the
  tiers rank cars within each date. So the rule was changed to the per-year average. On
  that measure boosting's advantage is **+0.002 (95% interval −0.015 to +0.020)**, which
  includes 0, so the logistic regression stays.

Both models, judged the same way (after the matching fix):

| | Logistic regression (chosen) | Boosting (`boosting_large`) |
|---|---|---|
| Tuning, average precision (average of 2021–2023) | 0.655 | 0.657 |
| Tuning, per year | 0.704, 0.677, 0.584 | 0.677, 0.680, 0.615 |
| Tuning, ROC AUC | 0.676 | 0.677 |
| 2025 exam, average precision | 0.584 | 0.594 |
| 2025 exam, ROC AUC | 0.667 | 0.646 |
| 2025 exam, precision in the top 15% | 60.7% | 69.9% |
| Backtest ROC AUC, 2021 to 2025 | 0.688, 0.704, 0.634, 0.721, 0.662 | 0.672, 0.712, 0.646, 0.723, 0.641 |
| 2025 tiers (High / Medium / Low recalled) | 59% / 59% / 33% | 66% / 53% / 34% |

Boosting did better in the 2025 exam's top 15% and kept High above Medium in 2025, and
worse on the exam's ROC AUC. The rule was set on the tuning years only; these later
numbers were not used to choose.

**The gate.** On the tuning years, the chosen model (timing set, logistic regression)
scored average precision 0.655 and ROC AUC 0.676. The best rules scored 0.597 (most
recent recalls) and 0.649 (newest recall or launch). The model beat them on both, so it
was saved. If it hadn't, training would have stopped with an error and saved nothing.

## Results

### Every year, judged the same way

| Year | Recalled | Model ROC AUC | Best rule ROC AUC | High | Medium | Low |
|---|---|---|---|---|---|---|
| 2021 | 54% | 0.688 | 0.659 | 78% | 63% | 40% |
| 2022 | 47% | 0.704 | 0.638 | 73% | 55% | 32% |
| 2023 | 47% | 0.634 | 0.650 | 63% | 51% | 38% |
| 2024 | 31% | 0.721 | 0.694 | 64% | 36% | 18% |
| 2025 | 46% | 0.662 | 0.662 | 59% | 59% | 33% |

How to read the columns:
- **Recalled:** the share of all cars that had a recall within 12 months.
- **High / Medium / Low:** the same share for each tier.
- **Best rule:** the best of the three rules in that year, picked after the fact.

The years 2021–2023 are also the tuning years, so they flatter the model a little.

### The 2025 exam (2,236 car-quarters, 46% had a recall within 12 months)

| Method | Average precision | ROC AUC | Precision in the top 15% |
|---|---|---|---|
| Rule: newest recall or launch | 0.605 | 0.662 | 64.9% |
| Final design (timing set) | 0.584 | 0.667 | 60.7% |
| Rule: most recent recalls | 0.528 | 0.583 | 58.9% |
| Rule: most complaints in 6 months | 0.481 | 0.513 | 52.4% |
| First design (no complaints) | 0.529 | 0.616 | 47.6% |

Random guessing would score about 0.461 average precision and 46% in the top 15%.

### What this means, honestly

1. **The model is about as good as the best simple rule, not better.**
   - **On the 2025 exam,** "newest recall or launch" was ahead on average precision and
     the top 15%, and the model very slightly ahead on ROC AUC. Model minus rule (95%
     intervals, resampling whole models):
     - ROC AUC: +0.005 (−0.021 to +0.033)
     - average precision: −0.021 (−0.048 to +0.008)
     - top 15%: −4.7 points (−11.2 to +1.5)

     Every interval includes zero, so neither is clearly better.
   - **Year by year,** the model was ahead of the best rule on both measures in 2021, 2022
     and 2024, and behind on both in 2023:
     - 2023: the complaints rule had higher average precision (0.634 against 0.584), and
       the newest-recall rule higher ROC AUC (0.650 against 0.634).
     - 2025: the newest-recall rule had higher average precision (0.605 against 0.580);
       ROC AUC was the same (0.662).

     Of the two years not used for choosing, the model was ahead in 2024 and level or
     behind in 2025.
   - **By make** (stress test 4, ranking cars within each date as the dashboard does):
     clearly ahead of the rule for Audi and Mercedes-Benz, about equal for BMW, Lexus,
     Porsche and Toyota. For Honda, neither works (point 5).

   What the model adds is consistency: which rule is best changes from year to year, and
   the model was never far behind the best one. A one-line rule gets most of the way.
2. **It's clearly better than the first design and than complaint counts.** Against the
   first design on the 2025 exam:
   - average precision: +0.054 (95% interval +0.010 to +0.099)
   - top 15%: +13.0 points (+2.1 to +23.5)
3. **The scores are not percentages.** In the backtests, the model's average score was
   far from the real recall rate:

   | Year | Really recalled | Model's average score |
   |---|---|---|
   | 2021 | 54% | 76% |
   | 2022 | 47% | 75% |
   | 2024 | 31% | 47% |
   | 2025 | 46% | 39% |

   A score of 0.65 would mean different things in different years. So the dashboard
   shows tiers with their track record, not "a 65% chance."
4. **Across all cars, the tiers held their order in four of five years. In 2025, High and
   Medium were level:**

   | Tier | Share of its cars recalled within 12 months, 2021–2025 |
   |---|---|
   | High | 59% to 78% (average 67%) |
   | Medium | 36% to 63% (average 53%) |
   | Low | 18% to 40% (average 32%) |
   | All cars | 31% to 54% (average 45%) |

   The line between High and Medium is fragile:
   - In 2025, High was 0.1 point **below** Medium (59.1% against 59.2%). Before the plug-in
     fix, High was 1.4 points ahead; the RAV4 Prime and Prius Prime recalls had been
     counted for the gasoline cars.
   - With other cut points (stress test 5), the order held in four of six cases: it fails
     at the dashboard's own cut points (2025, by 0.1 point) and if Medium ended at the top
     40% instead of the top 50%.
   - Split into five equal groups, 2025 didn't fall steadily from the riskiest group to
     the safest.

   The clear, dependable split is between Low and the rest. In the two years not used
   for tuning:
   - 2024: High 64%, Medium 36%, Low 18%
   - 2025: High 59%, Medium 59%, Low 33%
5. **The tiers work very differently by make.** Tiers are still set among all cars, as on
   the dashboard; this only splits the counting by make (2021–2025 pooled, car-quarters
   in brackets):

   | Make | High | Medium | Low | Tiers |
   |---|---|---|---|---|
   | Toyota | 82% (141) | 49% (414) | 27% (835) | in order |
   | Porsche | 82% (49) | 50% (117) | 19% (314) | in order |
   | Mercedes-Benz | 74% (439) | 53% (530) | 35% (377) | in order |
   | Lexus | 70% (33) | 50% (166) | 17% (717) | in order |
   | BMW | 57% (254) | 45% (530) | 40% (536) | in order |
   | Audi | 49% (190) | 57% (851) | 30% (1,001) | **High below Medium** |
   | Honda | 56% (155) | 52% (315) | 65% (312) | **not separated** |

   - **Honda:** the tiers say nothing. 58% of Hondas got a recall within 12 months,
     whatever their tier. For the other makes, recalls drop as cars age. Honda's stay at
     about 60% at every age, so "newer means riskier" doesn't fit Honda, and no rule
     based on timing does either.
   - **Audi:** High Audis got recalls less often than Medium ones (49% against 57%), and
     Low was clearly lower (30%). Before the plug-in fix, High and Medium were both 58%;
     the e-tron recalls had been counted for the gasoline Q8, A6, S6 and RS cars.
   - **Small groups:** Lexus High (33) and Porsche High (49) rest on few car-quarters.

   So the dashboard shows each car's own make's record, with a plain note for Honda and
   Audi. Two tiers count as "about the same" when they're less than 5 points apart; when a
   higher tier is clearly below a lower one, the note says so. The
   model is **not** changed for Honda. Adding the make as an input can't fix the order
   within Honda, and a separate Honda model would learn from only 10 Honda models.
6. **Complaints didn't improve the score, so the final model doesn't use them.**
   - Adding the complaint inputs to the timing set lowered the score on the tuning years
     (average precision 0.635 against 0.655).
   - It also lowered it on the 2025 exam: ROC AUC −0.031 (95% interval −0.060 to −0.002).

   A likely reason: 525 of the 544 linked campaigns (97%) were started by the
   manufacturer (the recall file's INFLUENCED_BY field), and complaint volume is only
   weakly linked to those (ROC AUC 0.47–0.64 by year).

   Complaints line up better with the 19 campaigns started by NHTSA's investigators:
   ROC AUC 0.69–0.88 from 2020 to 2024, though some years have only 1 to 4 such rows.
   2025 reversed this (0.39), because a few broad campaigns covered many cars at once.
   With so few campaigns, this is a finding to report, not something to model.
7. **Complaints still point at the part.** Take the 752 car-quarters that had at least
   10 complaints in the past year and were then recalled. The recall involved the part
   owners complained about most in 18% of them. If the parts were shuffled between cars,
   the rate would be 11% (95% of shuffles fell between 9% and 13%). That's why the
   dashboard shows the top complaint part under "what to watch," separately from the tier.
8. **What the model leans on:**
   - **Most:** car age (newer cars get more recalls, which points to launch problems),
     recalls in the last 12 months, and how recently a sister model year was recalled.
   - **Nothing measurable:** two inputs, "ever recalled" and "sister model years'
     recalls in 12 months." Shuffling them changed average precision by −0.001 and
     −0.005.

### An example from the exam

On April 1, 2025, the exam model rated the 2024 Toyota Tundra High. Its rating came from
its age and its recall timing. Separately, its "what to watch" signals showed rising
engine complaints:
- 40 complaints in the previous 3 months, against 14 in the 3 before
- 31% of its complaints were about the engine

On November 6, 2025, Toyota recalled 2022–2024 Tundras with the V35A engine, because
debris left from manufacturing could make the main bearings fail (campaign 25V767000).
More cases are listed in `docs/recall_radar_results.md`.

## Stress tests

`python -m src.ml.stress_tests` asks questions whose answer could have been "no," and
writes the answers to `docs/recall_radar_stress_tests.md`.

| Question | Answer |
|---|---|
| Does the model use information from the future? | No. Deleting every event after three different dates changed none of the inputs before those dates. |
| Were cars added to recall campaigns later? | No sign of it. In NHTSA's file, every record was added within 5 days of its report date. |
| What if recalls became known 30 days late? | ROC AUC drops by 0.002 to 0.032, depending on the year. The real delay is a few days. |
| Does it work for a make it has never seen? | Less well. Trained without a make, it ranks that make's cars at 0.63 ROC AUC instead of 0.68. |
| Does it work for every make? | No. See "Results", point 5. |
| Do the tiers stay in order with other cut points? | In four of six cut-point settings. At the dashboard's own cut points, High fell 0.1 point below Medium in 2025. See point 4. |
| Do today's tiers change when the training data changes a little? | Little. Across 50 retrainings on resampled data, 92% of cars kept their tier at least 90% of the time, and no car ever jumped between High and Low. |
| Can broken scores reach users? | No. Scoring stops with an error, and saves nothing, if the scores are too alike to rank (for example, all equal). |

## Development history

- **First version:** boosting models, raw complaint counts, one check year. It scored
  **below** the "most recent recalls" rule on the 2025 exam (ROC AUC 0.606 at the time).
- **Versions 0 and 1:**
  - complaint volume became a rank among cars on the same date
  - boosting models were held to sensible directions
  - the model was chosen on three check years

  Version 0 beat the two rules it was compared with. An earlier copy of this card said
  it "ranks cars better than either rule overall." That was true only against those two
  rules. An audit on November 30, 2026 added a third, stronger rule ("newest recall or
  launch"), and version 0 lost to it on the 2025 exam (on today's data: ROC AUC 0.621
  against 0.671).
- **Version 2 (this one)** fixed that in three steps:
  1. **Inputs:** age capped at 4 years, log scales for months, and recalls of sister
     model years.
  2. **Fair choice:** the model is chosen on the tuning years only. It must beat the
     strongest simple rule there, or nothing is saved. Every year from 2021 to 2025 is
     reported the same way.
  3. **Honest tiers:** the dashboard shows each tier's track record instead of a
     percentage. Scores are rounded to 3 decimals before ranking, the same precision the
     database stores, so the tiers are the same on any computer and match the dashboard.
- **Stress-test round (December 1, 2026),** prompted by an independent review:
  - **13 recalls the matching rules had missed are now linked:** 12 for the Metris vans
    and one for a 2020 AMG GLE63. Before this, the Metris looked recall-free, which made
    Mercedes' Low tier look cleaner than it was (20% instead of 35%).
  - **Each make's track record** is saved, and the dashboard shows it.
  - **A scoring guard** stops tiers being made from scores that are too alike.
  - **"Not checked" complaints:** complaint signals are blank for cars whose complaints
    were never downloaded.
  - **One way of counting the top 15%:** the uncertainty intervals now rank it within
    each date, like the results table and the dashboard (before, they pooled all dates).
  - **A stress-test report.**

  The model design didn't change. The numbers moved slightly because of the 13 recalls.

- **Plug-in matching fix and a model-choice rule (December 1, 2026):**
  - **Plug-in and electric versions no longer count as the gasoline car** (see "Data").
    28 NHTSA recall names were affected, for example the RAV4 Prime, Prius Prime, Lexus
    plug-in hybrids, Porsche E-Hybrids, Audi e-trons and "A7 E". 4 of the 2021 RAV4's 5
    recalls were RAV4 Prime only; it now has 1. Linked campaigns went from 562 to 544.
  - **The database uses the model's linking** for recalls and complaints, so the
    dashboard's counts and the model's inputs agree car by car.
  - **Simpler model first** (see "How it was chosen and tested"): added after this
    retrain, when boosting would otherwise have replaced the logistic regression.
  - The logistic regression was retrained on the fixed data. 9 of 559 cars changed tier
    (3 High to Medium, 3 Medium to High, 3 Medium to Low). Tuning average precision went
    from 0.666 to 0.655 and the 2025 exam from 0.592 to 0.584 (ROC AUC 0.668 to 0.667).
    In 2025, High no longer beats Medium (point 4), and Audi's High tier fell below its
    Medium tier (point 5).
  - **New model version `v2.1-logistic_C1-data20261112`.** The fixed model would
    otherwise have shared `v2-logistic_C1-data20261112` with the old one, because the
    version only names the design, the model and the data end date. The revision now
    goes up when the model changes without a new design (`DESIGN_REVISIONS` in
    `src/ml/train.py`). A database that still holds the old version's scores shows only
    the newest scoring run: `TIERS_SQL` reads just that run, and
    `autoatlas.compare_vehicles` already took each car's newest score.

**About the 2025 exam.** The audit looked at every year's results, including the 2025
exam, before version 2 was designed. Version 2's settings were chosen on 2021–2023 only.
But its inputs were inspired by the "newest recall or launch" rule, which did well in
those checks. So no year is a perfectly untouched test. The fairest evidence is the
pattern across all five years, not any single number.

## Limits

- **No better than a simple rule.** See "Results", point 1. A one-line rule gets most of
  the way.
- **Very uneven by make.** For Honda the tier says nothing, and for Audi High and Medium
  meant the same. See point 5.
- **High and Medium can be close.** In 2025 they were level (High 0.1 point below Medium),
  and for Audi High was below Medium. Low against the rest is the dependable split.
- **Relative, not absolute.** Tiers compare cars on the same date. The track record
  comes from five years, and a future year can fall outside those ranges.
- **New makes.** The model ranks a make it has never seen less well (stress tests).
- **Car families, not individual cars.** Recalls are matched by model name, not VIN.
  A family like `BMW|3 SERIES|2021` groups many trims, so it gets a recall more often
  than a single trim would. The Metris vans share their recalls and complaints, because
  NHTSA doesn't say which van a record is about.
- **Scope.** 7 makes, model years 2020–2025, gasoline and hybrid cars only. EVs and
  plug-in hybrids aren't in the EPA data used here, and their recalls and complaints are
  left out even when NHTSA files them under a gasoline model's name. A plug-in name
  without a marker word (for example BMW's "X5 HYBRID", the X5 xDrive45e) still links.
  "HYBRID" can't be a marker word: EPA lists ordinary hybrids under trim names without
  it ("ES 300h", "Sienna AWD"), so it would wrongly unlink 59 names, from the Lexus ES
  Hybrid to the Toyota Tundra Hybrid. EPA even marks the 2021 X5 xDrive40i as a hybrid.
- **Broad campaigns.** One campaign can cover dozens of models at once (for example,
  software recalls across a whole brand). Car-level signals can't anticipate those.
- **Complaint coverage for "what to watch."** 68 of the 559 cars never had their
  complaints downloaded, because their names weren't in the download list. Their
  complaint signals are left blank (`complaints_checked` is false), and the dashboard
  should say "not checked," not "no complaints." Complaint numbers also grow with how
  popular a car is, and there are no sales numbers to adjust for that. This doesn't
  affect the tier, which uses no complaints.
- **Two complaint periods.** The model files count "last 12 months" up to the data end
  date (November 12, 2026). The database counts up to its newest complaint
  (November 24, 2026). The dashboard should take complaint numbers from the database
  only, with that date.
- **Dates.** For 40 campaigns, the API and the bulk file disagree on the report date by
  exactly 1 day. The bulk file's date is used.

## How to run

```bash
python -m src.ingest_nhtsa_recalls_flat   # recall answers (bulk file)
python -m src.ml.features                 # data/ml/recall_features.parquet
python -m src.ml.train                    # models/recall_radar/, docs/recall_radar_results.md
python -m src.ml.score                    # data/ml/recall_risk_scores.csv and the two track-record files
python -m src.ml.score --to-db            # also saves scores in autoatlas.recall_risk_scores
python -m src.ml.stress_tests             # docs/recall_radar_stress_tests.md (under a minute)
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

- **Show the tier, both track records, and the date.** Suggested wording for most cars:

  > **Recall Radar: High.** Compared with other cars on November 12, 2026, this car is
  > in the top 15%. In 2021–2025, 59% to 78% of cars in this tier got a recall within
  > 12 months (all cars: 31% to 54%). For Toyota cars in this tier: 82%. It's an early
  > warning based on recall history and age, not a guarantee.

  When `make_tier_note` is filled in (Honda and Audi), show that note right under the
  tier, for example: "In 2021–2025, the tiers did not separate Honda cars: 58% of them got
  a recall within 12 months, whatever their tier."
- **Don't show `risk_score` as a percentage.** It's only for ordering cars. To show a
  position, use `share_scored_higher` (e.g. "riskier than 97% of cars on this date").
- **Reading from the database:**
  - `TIERS_SQL` in `src/ml/score.py` turns stored scores into `share_scored_higher` and
    `risk_level`. It uses the same rule the track record was measured with, and returns
    only the latest scoring run (newest `as_of_date`, then the version written last), so
    older versions' rows never give a car a second outlook.
  - Use the latest `as_of_date` for the model version.
  - Join the all-car record from `data/ml/tier_track_record.csv` on `risk_level`, and the
    make's record from `data/ml/tier_track_record_by_make.csv` on `make` and `risk_level`.
- **Under "what to watch,"** show the car's own signals:
  - the top complaint part and its share
  - whether complaints are rising
  - recalls in the last 12 months

  These come straight from the data and don't depend on the model. Take complaint counts
  from the database, with its date. Say "not checked" when `complaints_checked` is false.
