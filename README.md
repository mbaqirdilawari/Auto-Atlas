![AutoAtlas: compare cars on what happens after you buy](docs/images/autoatlas-banner.png)

# AutoAtlas
### Automotive Comparison and Ownership Cost Analytics Platform

[![CI](https://github.com/mbaqirdilawari/Auto-Atlas/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/mbaqirdilawari/Auto-Atlas/actions/workflows/ci.yml)
![Python 3.12](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)
![PostgreSQL 16](https://img.shields.io/badge/PostgreSQL-16-4169E1?logo=postgresql&logoColor=white)
![Polars](https://img.shields.io/badge/Polars-2.2-CD792C?logo=polars&logoColor=white)
![Prefect 3](https://img.shields.io/badge/Prefect-3-070E10?logo=prefect&logoColor=white)
![scikit-learn](https://img.shields.io/badge/scikit--learn-1.9-F7931E?logo=scikitlearn&logoColor=white)
![Streamlit](https://img.shields.io/badge/Streamlit-1.67-FF4B4B?logo=streamlit&logoColor=white)
![Docker Compose](https://img.shields.io/badge/Docker-Compose-2496ED?logo=docker&logoColor=white)
![pytest](https://img.shields.io/badge/tests-pytest-0A9EDC?logo=pytest&logoColor=white)

[Quick start](#quick-start) · [How it works](#how-it-works) · [Dashboard](#dashboard) · [Recall Radar](#recall-radar) · [Data sources](#data-sources) · [Testing](#testing)

## Project Overview

AutoAtlas is a data engineering project that integrates automotive information from multiple public sources to support vehicle comparisons.

The full project report is in [docs/AutoAtlas_Report.pdf](docs/AutoAtlas_Report.pdf).

The project walkthrough video is in [docs/AutoAtlas_Video.mp4](docs/AutoAtlas_Video.mp4).

The platform is designed to help users compare vehicles based on fuel efficiency, estimated annual fuel expenses, and historical safety recalls.

This repository contains a modular Python data pipeline that ingests, transforms, validates, and prepares automotive datasets for PostgreSQL and downstream analytics.

## Quick start

You need only Docker. From the repository root:

    docker compose up --build -d     # or: make docker-up

Then open http://localhost:8501. The first start builds the image and takes a few minutes. "Run Everything with Docker" below has the details.

## How it works

```mermaid
flowchart LR
    subgraph SOURCES["Public data sources"]
        EPA["EPA Fuel Economy<br/>bulk CSV"]
        NHTSA["NHTSA<br/>recalls API, recall file,<br/>complaints"]
        EIA["EIA<br/>weekly gas prices"]
    end

    subgraph PIPELINE["Ingest and clean (Python, Polars)"]
        INGEST["ingest_* modules"] --> CLEAN["transform, mapping,<br/>merge_recalls"] --> FILES[("data/processed<br/>cleaned CSV files")]
    end

    PREFECT{{"Prefect flow"}}
    DB[("PostgreSQL 16<br/>autoatlas schema")]
    ML["Recall Radar (scikit-learn)<br/>features, train, score"]
    DASH["Streamlit dashboard"]

    EPA --> INGEST
    NHTSA --> INGEST
    EIA --> INGEST
    FILES -->|load_postgres, load_complaints| DB
    FILES -->|features| ML
    ML -->|recall_risk_scores| DB
    DB -->|compare_vehicles| DASH
    ML -.->|track record, reasons| DASH
    PREFECT -.runs.-> PIPELINE
    PREFECT -.runs.-> DB
    PREFECT -.runs.-> ML
```

The Prefect flow runs each step in order: download and clean, check, load into PostgreSQL, then Recall Radar. The dashboard reads the database and Recall Radar's track-record files. [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) has the full system diagram and the steps of the Prefect flow.

## Project structure

    src/         download, clean, check and load scripts, and the Prefect flow (flow.py)
    src/ml/      Recall Radar: features, training, scoring and stress tests
    dashboard/   the Streamlit app: pages in views/, every SQL query in queries.py
    sql/         the PostgreSQL schema, views, query functions and validation checks
    tests/       Pytest tests and the SQL tests (run_tests.sh)
    docs/        the architecture, the Recall Radar model card and results, the dashboard plan
    data/        cleaned CSV files (processed/), Recall Radar features and scores (ml/), name aliases (reference/)

## Data Sources

1. **EPA Fuel Economy Data**
   - Source: https://www.fueleconomy.gov/feg/download.shtml
   - Vehicle specifications, model years, fuel types, and MPG ratings.

2. **NHTSA Vehicle Recalls API**
   - Source: https://www.nhtsa.gov/nhtsa-datasets-and-apis
   - Historical recall campaigns, affected vehicle models, and recall descriptions.

3. **U.S. Energy Information Administration (EIA)**
   - Source: https://www.eia.gov/petroleum/gasdiesel/
   - Weekly regional gasoline prices for regular and premium fuel.

4. **NHTSA bulk recall file**
   - Source: https://static.nhtsa.gov/odi/ffdd/rcl/FLAT_RCL_POST_2010.zip
   - NHTSA's complete recall file. The database and Recall Radar take recalls from it (`recalls_flat.csv`).

5. **NHTSA complaints API**
   - Source: https://api.nhtsa.gov/complaints/complaintsByVehicle
   - Owner complaints for each make, model and year (`complaints_clean.csv`).

## Technology Stack

- Python
- Polars
- Requests
- PostgreSQL 16 (psycopg driver)
- Prefect (orchestration)
- Pytest
- Docker and Docker Compose (one command starts the database, the pipeline and the dashboard)
- GitHub Actions (continuous integration)
- Git/GitHub

## Data Pipeline Architecture

The ingestion and transformation pipeline consists of the following modules:

- `ingest_epa.py`: Downloads EPA vehicle data.
- `transform.py`: Cleans and standardizes vehicle specifications.
- `inspect_nhtsa_models.py`: Retrieves NHTSA model catalogs.
- `build_model_mapping.py`: Identifies potential EPA-NHTSA model matches.
- `prepare_recall_targets.py`: Generates recall lookup targets.
- `ingest_nhtsa.py`: Retrieves initial recall records.
- `ingest_nhtsa_targets.py`: Retrieves expanded recall records.
- `merge_recalls.py`: Combines and deduplicates recall records.
- `ingest_eia.py`: Downloads and cleans gasoline prices.
- `validate_handoff.py`: Validates datasets and produces matching audit files.
- `pipeline.py`: Runs the complete workflow.
- `ingest_nhtsa_recalls_flat.py`: Downloads NHTSA's complete recall file and keeps the recalls for our cars.
- `ingest_nhtsa_complaints.py`: Downloads NHTSA owner complaints for every model in the NHTSA catalog.
- `load_complaints.py`: Loads `complaints_clean.csv` into the database.
- `flow.py`: Runs the whole pipeline as a Prefect flow (the steps are listed in `flow_steps.py`).
- `ml/`: Recall Radar. `data.py` links recalls and complaints to cars, `features.py` builds one row per car per quarter, `train.py` trains and tests the model, `score.py` scores every car, and `stress_tests.py` checks the model on the real data.

## Setup Instructions

Create and activate a virtual environment:

    python3 -m venv .venv
    source .venv/bin/activate

Install dependencies:

    python -m pip install -r requirements.txt

Run the complete pipeline:

    python -m src.pipeline

Validate existing outputs without downloading again:

    python -m src.pipeline --check

Run automated tests:

    python -m pytest tests/ -v

### Shortcuts

A `Makefile` wraps the common commands:

    make install     # create .venv and install dependencies
    make db-up       # start a local PostgreSQL 16 in Docker
    make load        # create the schema and load the cleaned CSVs
    make psql        # open a SQL prompt
    make test        # tests that need no database
    make test-all    # every test, as CI runs them
    make docker-up   # everything in Docker (see below)

Run `make help` for the full list. `make test-all`, `make pipeline` and `make db-reset` delete or overwrite data, so they ask for confirmation first. `make test-all` also refuses to run unless the test database's name contains `test`.

## Run Everything with Docker

The only thing to install is Docker. No Python, no virtual environment and no database setup are needed.

    docker compose up --build -d     # or: make docker-up

Then open http://localhost:8501 for the dashboard ([`dashboard/README.md`](dashboard/README.md) explains each page). The first start builds the image, which takes a few minutes; after that it starts in about 20 seconds.

`docker-compose.yml` starts three containers, in this order:

1. **`db`**: PostgreSQL 16. Its data is kept in a Docker volume, so it survives a restart.
2. **`pipeline`**: runs once and exits. The Prefect flow checks the cleaned files and loads them, then owner complaints and the Recall Radar scores are loaded. It downloads nothing, so it works without an internet connection, and it is safe to run again.
3. **`dashboard`**: the Streamlit app. It starts only after the pipeline has finished without an error.

The pipeline and the dashboard use the same image, built from the `Dockerfile` (Python 3.12, the pinned `requirements.txt`, an ordinary user instead of root).

More commands:

    make docker-test       # every test in a container, on a separate test database
    make docker-schedule   # also Prefect (http://localhost:4200) and the weekly gas price run
    make docker-logs       # follow the logs
    make docker-down       # stop; the data is kept
    make docker-reset      # stop and delete the data (asks first)

Settings are optional. To change the database password or a port, copy `.env.example` to `.env` and edit the copy. `.env` is in `.gitignore`, so a real password is never committed. The Docker database listens on port 5433 on your computer, so it does not clash with the one from `make db-up` (5432).

## Processed Datasets

The pipeline generates these datasets in `data/processed/`. The database and the dashboard take recalls from `recalls_flat.csv` and complaints from `complaints_clean.csv`; `recalls_clean.csv` is the earlier per-model lookup, kept for the matching audit.

### vehicles_clean.csv

EPA vehicle specifications.

Key columns:
- vehicle_id: Unique EPA vehicle configuration identifier
- make: Manufacturer
- model: EPA model name
- year: Model year
- combined_mpg: Combined fuel efficiency
- city_mpg: City fuel efficiency
- highway_mpg: Highway fuel efficiency
- fuel_type: Regular or premium gasoline
- base_model: EPA's grouping of trims (for example "330i xDrive" belongs to "3 Series")
- vehicle_class, engine_displ_l, cylinders, transmission, drive, powertrain: EPA specifications
- epa_annual_fuel_cost: EPA's own national fuel cost estimate

Current scope: 2,390 configurations across seven manufacturers, model years 2020-2025.

### recalls_clean.csv

NHTSA historical recall records.

Key columns:
- campaign_number: NHTSA recall campaign identifier
- make: Manufacturer
- model: NHTSA lookup model name
- year: Vehicle model year
- component: Affected vehicle component
- summary: Recall description
- consequence: Potential safety consequence
- remedy: Manufacturer's proposed remedy
- report_date: Recall report date
- model_key: Normalized model name
- source: Pilot or expanded ingestion source

Current output: 600 campaign-model-year records.

### recalls_flat.csv

NHTSA's complete recall file for the seven makes, the recall source for the database and Recall Radar.

Key columns:
- campaign_number: NHTSA recall campaign identifier
- make, model, year: the vehicle as NHTSA names it
- component: Affected vehicle component
- report_date: Recall report date
- vehicles_affected: Number of vehicles NHTSA lists for the campaign
- influenced_by: Who started the recall (the manufacturer or NHTSA)
- summary, consequence, remedy: Recall description, safety consequence and fix

Current output: 5,606 campaign-model-year rows from 748 campaigns, reported March 27, 2019 to November 12, 2026.

### complaints_clean.csv

NHTSA owner complaints, the complaint source for the database and the dashboard.

Key columns:
- odi_number: NHTSA complaint identifier
- make, model, year: the vehicle as NHTSA names it
- component: The part the owner named
- received_date: When NHTSA received the complaint
- incident_date: When the problem happened
- crash, fire, injuries, deaths: What the owner reported

Current output: 43,964 complaint-component rows from 30,370 complaints, received June 30, 2019 to November 24, 2026.

### gas_prices_clean.csv

EIA weekly gasoline prices.

Key columns:
- date: Weekly observation date
- region: Geographic region
- fuel_grade: Regular or Premium
- price_per_gallon: Retail price in USD

Current output: 20,157 observations across 28 geographic areas, covering January 2020 through November 2026.

## Additional Integration Files

- `vehicle_model_mapping.csv`: EPA-NHTSA model-name matching candidates and review statuses.
- `vehicle_recall_candidates.csv`: Candidate vehicle-recall links based on exact normalized model names.
- `unmatched_vehicles.csv`: EPA vehicles without exact-name recall candidates.
- `nhtsa_lookup_status.csv`: Pilot recall lookup audit.
- `nhtsa_expanded_lookup_status.csv`: Expanded recall lookup audit.
- `recall_targets.csv`: Make/model/year combinations selected for expanded API retrieval.

## Database (PostgreSQL)

The cleaned datasets are stored in PostgreSQL 16, in a schema named `autoatlas`.

- Schema, views and query functions: `sql/01_schema.sql`, `sql/02_queries.sql`
- Entity-relationship diagram: [`sql/ERD.md`](sql/ERD.md)
- Design decisions and how the CSVs become tables: [`sql/README.md`](sql/README.md)

Load the data (creates or updates the schema first, and is safe to re-run):

    export DATABASE_URL=postgresql://user:password@localhost:5432/autoatlas
    python -m src.load_postgres --init

The connection string is read from the `DATABASE_URL` environment variable and is never stored in the repository.

The loader groups the 2,390 EPA configurations into 559 cars (make, base model, year), translates NHTSA model names to those cars, and maps EIA regions and fuel grades to EIA codes. The dashboard reads one function:

    SELECT * FROM autoatlas.compare_vehicles(
        ARRAY['TOYOTA|RAV4|2021', 'HONDA|CR-V|2021'], 'NUS', 12000);

## Orchestration (Prefect)

The whole pipeline runs as one Prefect flow, defined in `src/flow.py`. The order of the steps is kept in `src/flow_steps.py`. A diagram of the system and of the flow is in [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md).

Each step (download, clean, check, load) is a Prefect task. The flow adds four things on top of running the scripts by hand:

- **Order:** steps always run in the right order, and the flow stops at the first step that fails, so a broken file is never loaded.
- **Retries:** steps that call a government website are tried again automatically, up to 3 times, one minute apart.
- **Checks:** after the load, the flow reads `autoatlas.pipeline_runs` and stops if the load did not succeed. The flow also records itself there as `prefect_flow`, so every run is logged.
- **Schedule:** gas prices are the only data that changes every week, and EIA collects them on Monday but publishes them on Tuesday at about 10 am Eastern time (Wednesday after a Monday holiday), so the weekly mode runs every Tuesday at 22:00 UTC (5 pm Eastern) instead of Monday, when it would only download last week's prices again. A delayed holiday week is picked up by the next run, because the price history is never deleted.

Run it (Docker running, `make db-up` done):

    make flow           # local: check and load the existing files, no downloads
    make flow-weekly    # newest gas prices, then check and load
    make flow-full      # download and clean everything again, then load (asks first)
    make flow-serve     # stay running and do the weekly run every Tuesday

Without `make`, set `DATABASE_URL` and run `python -m src.flow --mode local` (or `weekly`, `full`). Add `--with-ml` to also run the Recall Radar steps after the load.

To watch runs in the Prefect dashboard, run `prefect server start` in a second terminal and open http://127.0.0.1:4200.

The flow never runs `sql/00_reset.sql`, which deletes all data.

## Dashboard

The Streamlit dashboard (`dashboard/`) compares cars from model years 2020–2025 on what happens after you buy: what each car costs to drive where you live, its recall history, and its Recall outlook (how likely a new recall is in the next 12 months). Every number comes from the database when the page loads.

- **Home:** search for up to four cars, or start from a popular comparison.
- **Compare:** 2–4 cars side by side on cost to drive, recall history, owner complaints and Recall outlook.
- **Car profile:** one car in depth, with every trim, recall and complaint.
- **Browse cars:** all 559 cars in one table, with filters and sorting.
- **Fuel costs:** weekly EIA gas prices for your region against the U.S. average.
- **About the data:** how fresh each source is, how much is covered and how the Recall outlook works.

To open it, run `docker compose up --build -d` and go to http://localhost:8501. Without Docker, load the database and run `streamlit run dashboard/app.py` from the repository root. [`dashboard/README.md`](dashboard/README.md) explains each page, and [`DESIGN.md`](DESIGN.md) holds the colors, type, components and wording rules.

![Home: the 2021 Toyota RAV4 with its fuel cost, recalls and Recall outlook, and the 5-year fuel cost of the 2021 BMW X3 against the RAV4](dashboard/screenshots/home.png)

![Compare: the 2021 Toyota RAV4, Honda CR-V and BMW X3 with their 5-year fuel cost](dashboard/screenshots/compare.png)

## Recall Radar

Recall Radar is our model behind the Recall outlook. For each car it predicts whether the car will get a new recall within 12 months. The dashboard shows the result as a tier set among all cars: Higher (top 15%), Middle (next 35%) or Lower (the other 50%), each with its track record.

- **Inputs:** six timing inputs, such as the car's age, its recalls in the last 12 months and the months since its last recall. We tested owner complaints as inputs too; they lowered the 2025 exam's ROC AUC by 0.031 (95% interval −0.060 to −0.002), so we left them out.
- **Data:** 9,058 training rows (one car on one quarterly date) from July 2019 to October 2025, 4,079 of them with a recall within 12 months, built from the 544 of NHTSA's 748 campaigns that link to an EPA car.
- **Choosing the model:** we tuned on 2021–2023. A gradient-boosting model scored 0.002 higher average precision there, with a bootstrap interval of −0.015 to +0.020, so we kept the simpler logistic regression.
- **Testing:** 2025 was held back as the final exam. We also backtested every year from 2021 to 2025 (ROC AUC 0.634 to 0.721) and ran stress tests: across 50 retrainings on resampled data, 92% of cars kept their tier at least 90% of the time.

On the 2025 exam the model scored average precision 0.584 and ROC AUC 0.667, close to the simple rule "newest recall or launch" (0.605 and 0.662) and above random guessing (about 0.461). Over 2021–2025, 59% to 78% of Higher cars got a recall within 12 months against 18% to 40% of Lower cars, but in 2025 Higher and Middle were level (59.1% and 59.2%), and the tiers work much better for some makes than for others.

The model card, [`docs/recall_radar_model_card.md`](docs/recall_radar_model_card.md), has every table, the limits and how to rerun it.

## Data Quality and Limitations

The pipeline includes:

- Missing-value and data-type validation
- Duplicate removal
- Unique vehicle identifier checks
- Fuel efficiency and gasoline-price validation
- Model-name standardization
- Recall lookup auditing
- Automated Pytest tests

EPA and NHTSA do not consistently use identical model names.

Current validation identified 662 candidate vehicle-recall links involving 228 EPA vehicle configurations.

The remaining 2,162 configurations lack an exact-name recall candidate in the collected data. This does not mean they have zero recalls.

In the database, recalls come from NHTSA's complete recall file (`recalls_flat.csv`) and trims are grouped into cars, so all 559 cars have had their recalls checked. `compare_vehicles` still returns `recalls_checked`: if it is false for a car, a recall count of 0 means "not checked", not "no recalls".

Candidate matches are not verified trim- or VIN-specific recall applicability.

Historical recall counts should not be interpreted as definitive vehicle safety ratings.

Fuel expenses are estimates based on vehicle MPG, gasoline grade, regional prices, and assumed annual mileage. They do not represent complete ownership costs.

## Data Engineering Principles

How each principle shows up in the project, with examples.

**Modularity:** Separate ingestion, transformation, mapping, and validation modules.

- Each stage is its own module with one job. `src/build_db_tables.py` only reshapes data and has no database code; `src/load_postgres.py` only loads.
- `src/flow_steps.py` holds the order of the pipeline steps with no Prefect code in it, so the plan can be tested without starting Prefect.
- Every SQL query the dashboard runs is in one file, `dashboard/queries.py`.

**Reusability:** Functions can be reused when datasets are updated.

- One Docker image runs the pipeline, the dashboard and the tests.
- The same `upsert` function loads every table, including the complaints and the model's scores.
- The dashboard, the tests and a SQL prompt all call the same database function, `compare_vehicles`.

**Reliability:** Automated assertions, duplicate checks, API error handling, and Pytest tests.

- The load is one transaction made of upserts: a run that fails changes nothing, and a run that is repeated adds no duplicates. A test loads the data twice and compares the row counts.
- Steps that call a government website are retried up to 3 times by the Prefect flow, and the flow stops at the first step that fails.
- Every pull request runs the full test suite in GitHub Actions, and a second job starts the whole system in Docker.

**Observability:** Pipeline progress messages, API lookup audits, and summary statistics.

- Every load and every flow run writes a row to `autoatlas.pipeline_runs` with its status, rows loaded and rows rejected.
- Rejected rows are kept in `autoatlas.quarantine_rows` with the reason, instead of being dropped silently.
- The dashboard's "About the data" page shows when each source was last loaded and whether that run succeeded.

**Efficiency:** Targeted EPA filtering, deduplicated API lookup targets, and cached NHTSA responses.

- Tables are bulk-loaded with PostgreSQL `COPY` into a staging table, then merged with one `INSERT ... ON CONFLICT` statement.
- The weekly run downloads only the gas prices, the one source that changes every week.
- The Docker image installs dependencies in their own layer, so changing the code does not reinstall them. The dashboard caches query results for 10 minutes.

**Scalability:** Additional manufacturers and vehicle models can be incorporated by extending the existing pipeline.

- A new make or model year is only more rows: no table or query is tied to the current seven makes.
- The database is a separate service reached through `DATABASE_URL`, so the same code runs against the local container or a hosted PostgreSQL.

**Data Governance:** Source attribution, documented schemas, explicit matching limitations, and preservation of original model identifiers.

- The schema is documented in `sql/README.md` with a diagram in `sql/ERD.md`.
- `autoatlas.vehicle_name_map` records how each source name was matched to a car (the rule used and a confidence), so every link can be traced.
- A value that is not known is shown as "not checked", never as 0.

**Security:** Public government data sources, isolated Python environments, and separation of raw and processed data.

- The database address and password come only from the `DATABASE_URL` environment variable. `.env` is in `.gitignore` and `.dockerignore`, and `.env.example` contains local-only placeholder values.
- Containers run as an ordinary user, not root, and their ports are published on `localhost` only.
- CI uses a throwaway database with test-only credentials. The commands that delete data ask for confirmation, and the test run refuses a database whose name does not contain `test`.

## Testing

    python -m pytest tests/ -v          # Python tests
    tests/run_tests.sh                  # SQL tests (needs DATABASE_URL, empty test database)
    make docker-test                    # both of the above, inside a container

The tests that write to a database run only when `TEST_DATABASE_URL` is set. They wipe that database first, so it must never point at real data.

- **Ingestion and cleaning** (`tests/test_transform.py`, `tests/test_recalls_flat.py`, `tests/test_recalls_full.py`, `tests/test_complaints.py`): vehicle specifications, recall records, gasoline prices, model normalization, candidate links, NHTSA's bulk recall file and owner complaints. No test calls the network: they use small records shaped like the real responses.
- **Database loader** (`tests/test_load.py`): trim grouping, NHTSA name matching, recall splitting, EIA codes, key uniqueness and foreign keys on the real files, and one end-to-end run from the CSV files through PostgreSQL to `compare_vehicles`, loaded twice to prove that a repeated run changes nothing.
- **Database** (`tests/test_db.sql`): constraints, views and functions, run by `tests/run_tests.sh`.
- **Orchestration** (`tests/test_flow.py`): the order of the steps in every mode, retries on web steps, fresh gas price downloads, no step that resets the database, and one end-to-end run of the flow against PostgreSQL.
- **Recall Radar model** (`tests/test_ml_features.py`, `tests/test_ml_train.py`, `tests/test_ml_score.py`): features use only events before the cutoff date, training and scoring on small made-up data, and the database query that turns stored scores into tiers.
- **Dashboard** (`tests/test_dashboard.py`): number and wording rules (an unknown value is never shown as 0), the cost calculations, and the dashboard's queries against PostgreSQL.
- **Whole system** (the `docker` job in CI): builds the Docker image, starts the database, the pipeline and the dashboard with `docker compose up`, then checks that the data was loaded and the dashboard answers.

GitHub Actions (`.github/workflows/ci.yml`) runs all of these on every pull request and every push to `main`, against a PostgreSQL 16 container.

## Team and Roles

AutoAtlas was built by a team of five working in a highly collaborative manner, with every member taking complete ownership of their part. Everyone contributed to each other's work along the way, and the table below shows who led each part.

| Member | GitHub | Role | Main contributions |
| --- | --- | --- | --- |
| Nada Ali | [@Nada-a-ali](https://github.com/Nada-a-ali) | Data ingestion and transformation | Ingested EPA, NHTSA, and EIA data using Python; cleaned and standardized datasets with Polars; developed EPA–NHTSA model-name matching, validation audits, an automated pipeline (`src/pipeline.py`), and six passing Pytest tests. Prepared cleaned datasets for PostgreSQL integration. |
| Annemarie Horn | [@annemariehorn](https://github.com/annemariehorn) | Database design and SQL | Designed the PostgreSQL schema and its ERD, wrote `compare_vehicles` and the views, the SQL tests and the real-data validation report |
| Luel Beyene | [@luel-du](https://github.com/luel-du) | Loader, testing, CI and Docker | Built the database loader, the Python tests, the GitHub Actions CI and the Makefile, then the Docker image, the Docker Compose stack and the whole-system CI job, and wrote the principles and testing sections of this README |
| Shahad Baalkhashir | [@parvxi](https://github.com/parvxi) | Recall data, machine learning and dashboard | Added owner complaints and NHTSA's complete recall file, built Recall Radar (features, training, scoring, model card and stress tests), and built the Streamlit dashboard and its design system |
| Muhammad Baqir | [@mbaqirdilawari](https://github.com/mbaqirdilawari) | Orchestration and project coordination | Set up the repository and the task allocation, built the Prefect flow (run order, retries, run checks and the weekly schedule), its tests and the architecture diagrams, and wrote the project report |

### How we worked

- Each part was built on its own branch and merged through a pull request.
- GitHub Actions ran every test on each pull request, and a teammate reviewed it before it was merged.
- Tasks, deadlines and handoffs were agreed in a shared Slack group and a task allocation sheet.
