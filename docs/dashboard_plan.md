# AutoAtlas dashboard plan

Owner: Shahad. This file holds the decisions behind the dashboard (data rules, state, code
layout), so anyone (or any coding session) can work on it the same way. How it looks is in
`docs/dashboard_design.md`; where the two disagree about looks, the design file wins.
Update this file when a decision changes.

## Purpose and audience

AutoAtlas helps someone choose between 2–4 cars (model years 2020–2025). It answers three
questions:

1. What will it cost me to drive?
2. Has this car had problems?
3. Is a new recall likely soon?

A second audience is the graders and the team. They need to see that the data is real,
fresh and trustworthy, so that gets its own page.

The style is a decision workspace: calm, dense and honest. It is **not** a car showroom.

## Decisions already made

| Topic | Decision |
|---|---|
| Name of the model on screen | **Recall outlook** (never "risk"; a recall is a free repair, not a danger rating) |
| Start page | **Home**: the slogan, a car search, popular comparisons |
| Navigation | On top (`st.navigation(position="top")`), no sidebar |
| Pages | Home, Compare, Browse cars, Fuel costs, About the data; Car profile is hidden and opens from a car |
| Theme | Light only |
| Photos and 3D | None. An annotated line drawing of a generic crossover on Home and the Car profile |
| Main screen | **Compare**. It gets the most polish |
| Second ML model, chatbot, statistics wall on the home page | Not built |

## Pages

**Every page**
- Top navigation with the AutoAtlas logo; tab titles like "Compare · AutoAtlas".
- A two-line footer: the data sources and the dates they run to (from the database), and
  "Not a safety rating. Recalls are free repairs. Check a VIN at nhtsa.gov/recalls".
- If the database can't be reached: "Can't reach the database right now", never old
  numbers (the database is checked on every run, before any cached query).
- Old links `/explore` and `/data_methods` open Browse cars and About the data.

**Home**
- A teal band: the car count (computed), the slogan, a car search with "Compare" (never
  disabled; with nothing picked it says "Pick at least one car."), popular comparisons.
- The annotated drawing with live notes for the featured car (the 2021 Toyota RAV4 until
  the user picks one): fuel per year, recalls (count, latest part and year, or "not
  checked yet"), Recall outlook ("about 3 in 10").
- Three short value columns.

**Compare** (2–4 cars)
- Car cards: the name, body type and trim; a "Change trim" popover; Profile and Remove
  icon buttons; "Add a car" while there are fewer than 4.
- **Cost to drive** (one `st.fragment`): Region, miles per year (0–40,000) and "If gas
  prices change" (−$1.00 to +$2.00). An answer sentence ("Over 5 years, the 2021 BMW X3
  costs about $8,700 more to fuel than the 2021 Honda CR-V."), the 5-year total per car,
  the cost race chart and "Show details" with "Only show differences".
- **Recall history:** a sentence from database counts and a timeline (dashed "Not
  checked", "No recalls found").
- **Owner complaints:** last 12 months, the part named most, and the trend.
- **Recall outlook:** a card per car with ten dots, the tier word, the track record
  sentence and a "Why?" popover (`top_reasons`).
- Export to CSV (the numbers as the screen shows them) and a shareable link.
- No "winner", and no car is called cheaper or better.

**Browse cars**
- A search box, Make, Model year, Body type, and "More filters" (hybrid, fuel).
- A Sort control that keeps unknown values last in both directions (header sorting is
  off: Streamlit's own sort puts missing values first).
- Columns: Car, Profile link, Fuel per year (range, sorted by its low end), Best MPG,
  Recalls, Recall outlook (ten dots as text and the word). Ticking a row adds or removes
  the car from the shortlist; the tray above opens Compare.

**Car profile**
- A teal band: the name, body type, number of trims, "Add to compare", the "Your
  driving" popover, and the annotated drawing with this car's four notes (fuel, recalls,
  the part owners name most, outlook).
- Tabs: Overview (the recall timeline and the outlook card), Trims, Recalls (timeline,
  then the list: date, part, summary, remedy, campaign number), Complaints (monthly
  counts, top parts, trend), Recall outlook (with "Why this tier").
- A link to NHTSA's VIN lookup: https://www.nhtsa.gov/recalls

**Fuel costs**
- "How have gas prices changed where you live?": weekly EIA prices for the region against
  the U.S. average, regular and premium.
- The shortlist: "If gas goes up $0.50, your shortlist costs $X to $Y more a year." and a
  small table; a link to Compare's cost race.

**About the data**
- For each source: the date its data runs to, and the last pipeline run and its status
  (`autoatlas.pipeline_runs`).
- Coverage: cars with a recall lookup, cars whose complaints were downloaded, name
  matching (`v_source_coverage`), and a sentence about the loaded recall data computed
  from the recall tables.
- "559 cars (559 with a Recall outlook)", naming any car that wasn't scored.
- The Recall outlook's findings ("What to know"), computed from `metrics.json` and the
  make track record, so none is typed by hand.
- A summary of the model card and the stress tests, with both documents readable on the
  page.
- Team names and roles: to be written by Muhammad.

## Data rules (these must hold everywhere)

1. **Read from PostgreSQL** through `DATABASE_URL`, as Luel's handoff says. Use:
   - `compare_vehicles(ids, region, miles)` for the comparison and the car list on Browse
   - `fuel_cost_by_variant(region, miles)` for trims
   - `v_recall_history` for the recall list
   - `v_complaints_dedup` and `v_complaint_summary` for complaints
   - `v_latest_gas_price` and `gas_prices` for prices
   - `vehicles` for the car list
   - `pipeline_runs`, `v_source_coverage` and the recall tables for the data page

   The only files read directly are the ML outputs in `data/ml/` (or `AUTOATLAS_ML_DIR`)
   and the model's `metrics.json` (in `models/recall_radar/`, or `AUTOATLAS_MODEL_DIR`):
   - `tier_track_record.csv`
   - `tier_track_record_by_make.csv`
   - `recall_risk_scores.csv` (for `complaints_checked`, the make notes and `top_reasons`)
   - `metrics.json` (for the findings on About the data)

   **One scoring run.** The files are used only when their `model_version` and
   `as_of_date` equal the database's latest scoring run (`queries.check_scoring_run`).
   Otherwise every page treats them as missing: tiers still come from the database, "Why?"
   says "Reasons aren't available for this scoring run", no track record is shown, and
   only cars with complaints in the database count as checked.
2. **Unknown is never 0.**
   - Recalls: when `recalls_checked` is false, show "Not checked".
   - Complaints: when `complaints_checked` is false, show "Not checked". A car the
     Recall outlook didn't score counts as not checked.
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
7. **Fuel costs agree with the database.** With no gas change, Compare's numbers equal
   `fuel_cost_by_variant` / `fuel_cost_by_vehicle` to the cent (Python repeats
   PostgreSQL's rounding, including how it rounds a NUMERIC division; a test checks it).

## Recall outlook: how to show it

- **Tiers:** use `TIERS_SQL` from `src/ml/score.py` on `autoatlas.recall_risk_scores`
  (the latest scoring run). It gives the same tiers the track record was measured with.
- **Display:** ten dots and the tier word ("Lower outlook", "Middle outlook", "Higher
  outlook"). The filled dots are the make's record for that tier, in tenths
  (`make_tier_recalled`); for a make the tiers don't separate (`not_separated`, Honda),
  the make's overall record (`make_recalled`), with the dots and word in grey.
- **Sentence:** "About 3 in 10 Toyota model-years with a Lower outlook got a new recall
  within 12 months (2021–2025)." Neutral colors only (ink and grey), never red or green.
- **Make notes:** shown with the card; for `not_separated` makes the note leads.
- **"Why?":** `top_reasons` from `src/ml/score.py` (the inputs that pushed the score up,
  in plain words), with the note that they come from the model's fuller recall data.
- **Never** show `risk_score` as a percentage, and never use the words "risk", "safe" or
  "unsafe".
- **Footer:** "Not a safety rating. Recalls are free repairs. Check a VIN at
  nhtsa.gov/recalls."

## Look

The full spec is `docs/dashboard_design.md` ("Visual identity" first). In short:

| Token | Value |
|---|---|
| Canvas | #F6F5F1 (warm off-white) |
| Surface (cards) | #FFFFFF |
| Text | #111827 (primary), #4B5563 (secondary) |
| Hairlines | #E6E3DC |
| Accent | #0F4C5C (actions, selection, the teal band) |
| On the band | #5DCAA5 buttons and note dots, with #04342C text |
| Shortlist colors | #0072B2, #E69F00, #CC79A7, #56B4E9 (checked for color-blind safety; slots 2 and 4 are dashed in charts) |
| Status | Green, amber and red only for system status on About the data |
| Type | Inter with even-width numbers |

- Keep custom CSS small, and only target keyed containers (`.st-key-*`) and our own
  `aa-` classes, never Streamlit's internal class names.
- Controls show formatted numbers ("15,000 mi a year", "+$0.50 a gallon").
- Empty states: the mark, one sentence and an action; no blue info boxes.

## State

- **Session state:** the shortlist (up to 4 `vehicle_id`s), region, miles, the gas change,
  the chosen trim per car and the car shown on Car profile live in `st.session_state`.
- **Shareable links:** the same values are mirrored in `st.query_params` (`region`,
  `miles`, `gas`, `car`, `trim`, `profile`), so a copied link reopens the same view. Miles
  above 40,000 are clamped and snap to 1,000; the gas change snaps to $0.25.

## Code layout

```
dashboard/
  app.py            # navigation, logo, link state, page frame and footer
  queries.py        # every SQL query; returns DataFrames; cached with st.cache_data
  components.py     # formats, wording, cost math, charts, the drawing, shared page pieces
  views/            # home.py, compare.py, explore.py (Browse cars), car_profile.py,
                    # fuel_costs.py, data_methods.py (About the data)
  static/           # the logo, mark and icons
  README.md         # how to run it, what each page shows, screenshots
.streamlit/config.toml
tests/test_dashboard.py
```

The page files live in `views/`, not `pages/`: Streamlit treats a `pages/` folder as its
old auto-discovered multipage app, which would run a deep link like `/compare` without
`app.py`.

`tests/test_dashboard.py` covers the pure functions (formats, wording, natural
frequencies, "Not checked" rules, cost math, sorting, the drawing's HTML) and the queries
against the test database (skipped without `TEST_DATABASE_URL`, like the other database
tests).

## Quality bar

- **States:** every view handles loading, empty and error ("Can't reach the database
  right now"). Never show stale data quietly.
- **Speed:** cached queries, so interactions take under a second.
- **Accessibility:** color is never the only signal; keyboard use works (checked: Home →
  pick a car → Compare → Car profile); icon buttons have text labels for screen readers.
- **Phone:** every page works at 390px wide with no horizontal scrolling.
- **Pinned version:** `streamlit==1.67.0` in `requirements.txt`.

## Setup

```bash
make db-up                          # PostgreSQL 16 in Docker (needs Docker Desktop running)
export DATABASE_URL=postgresql://postgres:postgres@localhost:5432/autoatlas
python -m src.flow --with-ml        # load the data and run the Recall Radar steps
streamlit run dashboard/app.py      # from the repository root
```

The flow and the dashboard both read `DATABASE_URL`; the value above is the local database
that `make db-up` starts.

## Known data gaps (expected, not dashboard bugs)

About the data shows the current numbers, computed from the database and the model files.

- **Recalls:** with the loader on `main` (`recalls_clean.csv`), only some cars had a recall
  lookup and the rest show "Not checked". With PR #9 (`recalls_flat.csv`), every car is
  checked.
- **Complaints:** cars whose complaints were never downloaded show "Not checked".
- **Recall outlook:** every car with EPA data is scored.

## Build status

1. App shell, `queries.py`, Compare, Explore, Car profile with `top_reasons`, Fuel costs,
   Data and methods: done (first design).
2. Redesign (`docs/dashboard_design.md`) and the visual identity pass: done.
3. Fresh-database run, database-down, phone, keyboard, shared links, export and old links:
   checked.
4. Still to do: the team section on About the data (Muhammad).

## Demo path (about 2 minutes)

1. **Home:** the slogan and the drawing's notes. Click "2021 Toyota RAV4 vs 2021 Honda
   CR-V".
2. **Compare:** add the 2021 BMW X3. Read the 5-year difference sentence. Move miles to
   20,000 and gas to +$0.50; the lines move.
3. **Region:** switch to California, and the costs update.
4. **Recall history:** the X3's ten recalls against the RAV4's one, and the CR-V honestly
   "Not checked".
5. **Recall outlook:** the RAV4 at about 3 in 10, and the Honda note in grey.
6. **RAV4 profile:** the "Why?" reasons.
7. **About the data:** freshness, coverage and the stress tests.
