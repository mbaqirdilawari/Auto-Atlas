# AutoAtlas dashboard plan

Owner: Shahad. This file holds every decision made before building, so anyone (or any
coding session) can build the dashboard the same way. Update it when a decision changes.

## Purpose and audience

AutoAtlas helps someone choose between 2–4 cars (model years 2020–2025). It answers three
questions:

1. What will it cost me to drive?
2. Has this car had problems?
3. Is a new recall likely soon?

A second audience is the graders and the team. They need to see that the data is real,
fresh and trustworthy, so that gets its own page.

The style is a decision workspace: calm, dense and honest, like Linear, Stripe or
Bloomberg. It is **not** a car showroom.

## Decisions already made

| Topic | Decision |
|---|---|
| Name of the model on screen | **Recall outlook** (never "risk"; a recall is a free repair, not a danger rating) |
| Start page | **Explore**: a table of all cars, not a search-only landing page |
| Theme | Light only for now |
| Photos and 3D | None. Use the make, model, year and a body-type icon |
| Main screen | **Compare**. It gets the most polish |
| Second ML model, chatbot, statistics wall on the home page | Not built |

## Pages

The left-hand menu has **Explore, Compare, Fuel costs, Data and methods**. **Car profile**
opens when the user clicks any car.

Every page shows a **context bar** at the top:
- region (EIA code; default `NUS`, the U.S. average)
- miles per year (default 15,000, EPA's assumption and the database default)
- the shortlist (up to 4 cars)
- the data date

**Explore**
- A table of all cars with filters (make, year, body type, hybrid, premium fuel) and
  sorting on any column.
- Columns: car, best MPG, yearly fuel cost range for the user's region and miles, recalls
  (or "Not checked"), complaints in the last 12 months (or "Not checked"), Recall outlook.
- A "+ Shortlist" button on every row, and a shortlist bar with a "Compare →" button.

**Compare**
- Cars as columns. The car names stay visible while scrolling.
- Rows grouped into: Cost to drive, Efficiency, Recall history, Owner complaints, Recall
  outlook.
- A trim picker per car (from `fuel_cost_by_variant`) turns a cost range into one number.
- The headline is the 5-year fuel cost, with the difference in plain words ("$2,100 more
  over 5 years than the RAV4"), labelled "Estimated · assumes today's gas price and your
  miles". It is not a forecast.
- One chart: yearly fuel cost range per car (lowest, average and highest trim).
- No "winner". Export to CSV, and a shareable link (see "State").

**Car profile**
- A summary strip: MPG range, yearly fuel cost range, number of trims, each with its
  provenance label.
- Tabs: Overview, Trims, Recalls (timeline: date, part, summary, remedy, campaign
  number), Complaints (monthly counts, top parts, trend), Recall outlook.
- A link to NHTSA's VIN lookup: https://www.nhtsa.gov/recalls

**Fuel costs**
- Weekly gas price history for the chosen region against the U.S. average, regular and
  premium.
- A calculator: miles, price (defaults to the latest regional price, editable) and the
  shortlisted cars. It shows the yearly cost, the monthly cost and "if gas goes up $0.50,
  you pay $X more a year".

**Data and methods**
- For each source: the date its data runs to, and the last successful pipeline run
  (`autoatlas.pipeline_runs`).
- Coverage: cars with a recall lookup, and cars whose complaints were checked.
- Name-matching coverage (`v_source_coverage`).
- A short summary of the model card and the stress tests, with links to
  `docs/recall_radar_model_card.md` and `docs/recall_radar_stress_tests.md`.

## Data rules (these must hold everywhere)

1. **Read from PostgreSQL** through `DATABASE_URL`, as Luel's handoff says. Use:
   - `compare_vehicles(ids, region, miles)` for the comparison
   - `fuel_cost_by_variant(region, miles)` for trims
   - `v_recall_history` for the recall list
   - `v_complaints_dedup` and `v_complaint_summary` for complaints
   - `v_latest_gas_price` and `gas_prices` for prices
   - `vehicles` for the car list
   - `pipeline_runs` and `v_source_coverage` for the data page

   The only files read directly are the ML outputs in `data/ml/`:
   - `tier_track_record.csv`
   - `tier_track_record_by_make.csv`
   - `recall_risk_scores.csv` (for `complaints_checked` and the make notes)
2. **Unknown is never 0.**
   - Recalls: when `recalls_checked` is false, show "Not checked".
   - Complaints: when `complaints_checked` is false, show "Not checked".
3. **Complaint counts come from the database only,** with `complaints_data_as_of`. They are
   reports, not failure rates. Popular cars get more of them, and there are no sales
   numbers to adjust for that.
4. **Every number carries a provenance label:**
   - Observed (EPA, NHTSA, EIA)
   - Estimated (our fuel calculation)
   - Model (Recall outlook)
   - Not checked (no data)
5. **Every group of numbers shows its date.**
6. **Premium fuel:** show "Premium fuel (EPA)". EPA's data doesn't say whether premium is
   required or only recommended, so never claim either.

## Recall outlook: how to show it

- **Tiers:** use `TIERS_SQL` from `src/ml/score.py` on `autoatlas.recall_risk_scores`
  (the latest `as_of_date`). It gives the same tiers the track record was measured with.
- **Display:**

  | Internal tier | Shown as |
  |---|---|
  | High | ●●● Higher |
  | Medium | ●●○ Middle |
  | Low | ●○○ Lower |

  Use neutral colors (ink and gray). Never red or green.
- **Track record as natural frequencies,** worked out from the CSVs (round the share × 10).
  Example for Higher: "In 2021–2025, about 6 to 8 in 10 model-years in this tier got a new
  recall within 12 months. All cars: about 3 to 5 in 10."
- **The make's record,** from `tier_track_record_by_make.csv`. Example: "Toyota model-years
  in this tier: about 8 in 10 (based on 139 quarterly checks)."
- **Make notes:** when `make_tier_note` is filled in (Honda and Audi today), show the note
  directly under the tier. When the make's status is `not_separated` (Honda), the note
  leads and the dots are greyed out.
- **"Why this tier":** list only the inputs that pushed this car's score up, in plain
  words. Examples:
  - "On sale for 8 months"
  - "3 recalls in the last 12 months"
  - "A sister model year was recalled 2 months ago"

  This needs a small addition in `src/ml/score.py`: a `top_reasons` column built from
  each input's contribution (coefficient × standardized value) in the saved model. Add a
  test for it.
- **Never** show `risk_score` as a percentage, and never use the words "risk", "safe" or
  "unsafe".
- **Footer on every outlook panel:** "Not a safety rating. Recalls are free repairs. Check
  your own car's VIN at nhtsa.gov/recalls."

## Look

| Token | Value |
|---|---|
| Canvas | #F7F8FA |
| Surface | #FFFFFF |
| Text | #111827 (primary), #4B5563 (secondary) |
| Hairlines | #E5E7EB |
| Accent | #0F4C5C (actions and selection only) |
| Status | Green, amber and red only for system status on the data page, never for cars |
| Type | Inter with even-width numbers; sizes 28 / 20 / 16 / 14 / 12 |
| Spacing | 4 / 8 / 12 / 16 / 24 / 32 / 48 |

- **Layout:** sections are separated by space and thin lines, not stacks of boxes. Compact
  table rows, generous page margins.
- **Charts:** Altair, one shared theme. The title is the question the chart answers, and
  labels sit on the data where possible.
- **Shortlist colors:** the four colors must be checked for color-blind safety before use.
- **Styling:** set the theme in `.streamlit/config.toml`. Keep custom CSS small, and don't
  target Streamlit's internal class names, which change between versions.
- **Icons:** Streamlit's built-in Material icons.
- **One "car identity" component** (make, model, year, body icon) is used everywhere.

## State

- **Session state:** the shortlist (up to 4 `vehicle_id`s), region, miles and the chosen
  trim per car live in `st.session_state`.
- **Shareable links:** the same values are mirrored in `st.query_params`, so a link reopens
  the same comparison.

## Code layout

```
dashboard/
  app.py            # navigation, theme, context bar, shortlist
  queries.py        # every SQL query; returns DataFrames; cached with st.cache_data
  components.py     # car identity, provenance label, outlook panel, money and date formats
  pages/            # explore.py, compare.py, car_profile.py, fuel_costs.py, data_methods.py
.streamlit/config.toml
tests/test_dashboard.py
```

The dashboard gets its own folder, as the team's README plans ("ingestion, orchestration
and dashboard in their own folders").

`tests/test_dashboard.py` covers:
- the pure functions: formats, natural frequencies, "Not checked" rules, reasons
- the queries, against the test database, skipped without `TEST_DATABASE_URL` like the
  other database tests

## Quality bar

- **States:** every view handles loading, empty ("Add up to 4 cars to compare") and error
  ("Can't reach the database right now"). Never show stale data quietly.
- **Speed:** cached queries, so interactions take under a second.
- **Accessibility:** contrast at the WCAG AA standard, color never the only signal,
  keyboard use works.
- **Pinned version:** pin the Streamlit version in `requirements.txt` (one shared line).

## Setup on the Mac

```bash
git checkout feature/recall-radar && git pull
git checkout -b feature/dashboard          # builds on PR #7; open its PR after #7 is merged
make db-up                                  # needs Docker Desktop running
make load
python -m src.load_complaints
python -m src.ml.score --to-db
pip install streamlit                       # then pin the installed version in requirements.txt
streamlit run dashboard/app.py
```

## Known data gaps (expected, not dashboard bugs)

- **Recalls:** the database's recall tables come from `recalls_clean.csv`, so 314 cars show
  recalls as "Not checked" (for example the 2021 Honda CR-V). If the team loader switches
  to `recalls_flat.csv`, the real counts appear with no dashboard change.
- **Complaints:** 67 cars never had their complaints downloaded, so they show "Not
  checked".

## Build order

1. App shell: theme, navigation, context bar, shortlist.
2. `queries.py` and its tests.
3. **Compare.** Review it with Shahad in the browser before going on.
4. Explore.
5. Car profile, including the Recall outlook panel and `top_reasons`.
6. Fuel costs.
7. Data and methods.
8. A README section with screenshots.

## Demo path (about 2 minutes)

1. **Explore:** filter to 2021 compact SUVs, then shortlist the Toyota RAV4 and the Honda
   CR-V.
2. **Region:** switch to California and watch the costs update.
3. **Compare:** the 5-year fuel cost difference, then the recall history (including an
   honest "Not checked"), then the Recall outlook with the Honda note.
4. **Car profile:** the RAV4's recall timeline and its "Why this tier".
5. **Data and methods:** freshness, coverage and the stress tests.
