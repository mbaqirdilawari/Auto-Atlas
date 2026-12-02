# AutoAtlas dashboard

**Compare cars on what happens after you buy.** A Streamlit app that compares 2–4 cars
(model years 2020–2025) on what they cost to fuel where you live, their recall history,
owner complaints, and a Recall outlook shown with its track record. It reads the AutoAtlas PostgreSQL
database and the Recall Radar outputs in `data/ml/`.

## How to run it

From the repository root, with Docker Desktop running and the Python environment
installed (`make install`):

```bash
make db-up
export DATABASE_URL=postgresql://postgres:postgres@localhost:5432/autoatlas
python -m src.flow --with-ml
streamlit run dashboard/app.py
```

- `make db-up` starts PostgreSQL 16 in Docker.
- `python -m src.flow --with-ml` builds the schema, loads the cleaned data (cars, trims,
  recalls, complaints, gas prices) and runs the Recall Radar steps. On an empty database
  it takes a few minutes.
- `streamlit run dashboard/app.py` opens the app at http://localhost:8501. Run it from
  the repository root, so `.streamlit/config.toml` (the theme) is picked up.

The dashboard reads `DATABASE_URL`. If the database can't be reached, every page says so
instead of showing old numbers.

It also reads the Recall Radar files the pipeline wrote: `data/ml/` and
`models/recall_radar/metrics.json`, or the folders in `AUTOATLAS_ML_DIR` and
`AUTOATLAS_MODEL_DIR` (in Docker, the volumes shared with the pipeline). The files are used
only when they come from the database's latest scoring run (same `model_version` and
`as_of_date`); otherwise the pages show the tiers from the database without the files'
reasons or track record, and say "Reasons aren't available for this scoring run".

## What each page shows

**Home.** The number of cars, a search bar for up to four cars, and popular comparisons as
short chips. A drawing of a small SUV carries live note cards for one car (the 2021 Toyota
RAV4 until you pick another): fuel per year, its recalls, and its Recall outlook. Below the
band: one sentence about two cars (the 2021 BMW X3 and Toyota RAV4) with their 5-year cost
race drawn along a road from Buy to Year 5, three tiles (their recall timeline, the RAV4's
Recall outlook, regular gas prices in your region) and a strip saying how fresh each source
is. Every number comes from the database.

![Home: the 2021 Toyota RAV4 with its fuel cost, recalls and Recall outlook, and the 5-year fuel cost of the 2021 BMW X3 against the RAV4](screenshots/home.png)

**Compare** (the main screen). A teal band with the driving settings and one scoreboard card per
car (fuel over 5 years, recalls, Recall outlook), then a card per section.

![Compare: the 2021 Toyota RAV4, Honda CR-V and BMW X3 with their 5-year fuel cost](screenshots/compare.png)

- **Cost to drive:** the region, miles and gas change pills in the band set it. The answer
  sentence gives the 5-year difference, each car's 5-year total, and a chart of fuel cost
  adding up over five years. With no gas change, the numbers equal the database's fuel
  cost functions to the cent. "Show details" lists MPG, fuel type, trims and prices, and
  can hide rows that are the same for every car.
- **Recall history:** how many recalls each car has had, and a timeline of every
  campaign (hover a dot for the part, summary, remedy and NHTSA campaign number).
- **Owner complaints:** reports in the last 12 months, the part named most, and whether
  reports are rising.
- **Recall outlook:** ten dots for how often model-years of that make and tier got a new
  recall within 12 months, and "Why?" for what pushed the outlook up.
- **Export to CSV** saves the numbers as shown. The page address keeps the cars, trims,
  region, miles and gas change, so a copied link reopens the same comparison.

**Browse cars.** Every car in one table. One band above it holds the search box, filters
(make, year, body type, hybrid, fuel), a Sort control that keeps unknown values last, and the
car count. Tick a row to add the car to your shortlist; click a car's name to open its
profile.

![Browse cars: the filter band and the first rows of the table](screenshots/browse.png)

**Car profile.** One car in depth: its notes (fuel, recalls, the part owners name most,
outlook), then tabs for an overview, every trim with its fuel cost, the recall timeline
and list, complaints by month and by part, and the Recall outlook with its reasons.

![Car profile: the 2021 Toyota RAV4 with its cost to drive and recall history](screenshots/car-profile.png)

**Fuel costs.** Weekly EIA gas prices for your region against the U.S. average (regular
and premium), and what a $0.50 rise would add to each shortlisted car's yearly cost.

![Fuel costs: weekly regular and premium gas prices for the U.S. average](screenshots/fuel-costs.png)

**About the data.** How fresh each source is and its last pipeline run, how much is
covered (recall lookups, complaints, name matching), and how the Recall outlook works,
with its model card and stress tests.

![About the data: how fresh each source is and how much is covered](screenshots/about.png)

## How to read the numbers

- Every group of numbers says where it comes from and how recent it is: **Observed**
  (EPA, NHTSA, EIA), **Estimated** (our fuel calculation), **Model** (Recall outlook).
- **Unknown is never 0.** A car whose recalls were never looked up, or whose complaints
  were never downloaded, shows **"Not checked"**.
- Complaints are owner reports, not failure rates. Popular cars get more of them.
- The Recall outlook is not a safety rating. Recalls are free repairs; check a
  car's VIN at https://www.nhtsa.gov/recalls.
- No car is called a winner.

## Known data gaps

These are gaps in the loaded data, not dashboard bugs. About the data shows the current
numbers, computed from the database and the model files.

- **Recalls:** every car's recalls are checked (NHTSA's full recall file, `recalls_flat.csv`).
- **Complaints:** cars whose complaints were never downloaded show "Not checked".
- **Recall outlook:** every car with EPA data has one.

## For developers

- Code: `app.py` (navigation, link state, footer), `queries.py` (every SQL query,
  cached), `components.py` (formats, wording, cost math, charts, shared page pieces),
  `views/` (one file per page), `static/` (logo and icons).
- Decisions and data rules: `docs/dashboard_plan.md`. Look: `docs/dashboard_design.md`.
- Tests: `python -m pytest tests/test_dashboard.py`. Set `TEST_DATABASE_URL` to also run
  the database tests (that database is wiped first, so never point it at real data).
