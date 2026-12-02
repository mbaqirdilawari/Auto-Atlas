
# AutoAtlas
### Automotive Comparison and Ownership Cost Analytics Platform

## Project Overview

AutoAtlas is a data engineering project that integrates automotive information from multiple public sources to support vehicle comparisons.

The platform is designed to help users compare vehicles based on fuel efficiency, estimated annual fuel expenses, and historical safety recalls.

This repository contains a modular Python data pipeline that ingests, transforms, validates, and prepares automotive datasets for PostgreSQL and downstream analytics.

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

Then open http://localhost:8501 for the dashboard. The first start builds the image, which takes a few minutes; after that it starts in about 20 seconds.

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

The pipeline generates three primary datasets in `data/processed/`.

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

In the database, trims are grouped into cars, which raises coverage: 1,269 of the 2,390 configurations belong to a car whose recall lookup was run. `compare_vehicles` returns `recalls_checked`, which is false for cars that were never looked up.

Candidate matches are not verified trim- or VIN-specific recall applicability.

Historical recall counts should not be interpreted as definitive vehicle safety ratings.

Fuel expenses are estimates based on vehicle MPG, gasoline grade, regional prices, and assumed annual mileage. They do not represent complete ownership costs.

## Data Engineering Principles

**Modularity:** Separate ingestion, transformation, mapping, and validation modules.

**Reusability:** Functions can be reused when datasets are updated.

**Reliability:** Automated assertions, duplicate checks, API error handling, and Pytest tests.

**Observability:** Pipeline progress messages, API lookup audits, and summary statistics.

**Efficiency:** Targeted EPA filtering, deduplicated API lookup targets, and cached NHTSA responses.

**Scalability:** Additional manufacturers and vehicle models can be incorporated by extending the existing pipeline.

**Data Governance:** Source attribution, documented schemas, explicit matching limitations, and preservation of original model identifiers.

**Security:** Public government data sources, isolated Python environments, and separation of raw and processed data.

## Testing

    python -m pytest tests/ -v          # Python tests
    tests/run_tests.sh                  # SQL tests (needs DATABASE_URL, empty test database)

- **Ingestion and cleaning** (`tests/test_transform.py`, 6 tests): vehicle specifications, recall records, gasoline prices, model normalization, candidate links, and unmatched-vehicle coverage.
- **Database loader** (`tests/test_load.py`, 11 tests): trim grouping, NHTSA name matching, recall splitting, EIA codes, key uniqueness and foreign keys on the real files, and one end-to-end run from the CSV files through PostgreSQL to `compare_vehicles`. The end-to-end test runs when `TEST_DATABASE_URL` is set.
- **Database** (`tests/test_db.sql`, 35 assertions): constraints, views and functions, run by `tests/run_tests.sh`.
- **Orchestration** (`tests/test_flow.py`, 21 tests): the order of the steps in every mode, retries on web steps, fresh gas price downloads, no step that resets the database, and one end-to-end run of the flow against PostgreSQL (when `TEST_DATABASE_URL` is set).

GitHub Actions (`.github/workflows/ci.yml`) runs all of these against a PostgreSQL 16 container on every pull request and every push to `main`. A second job builds the Docker image, starts the whole stack with `docker compose up`, and checks that the database was loaded and the dashboard answers. `make docker-test` runs the same tests inside a container.

## Project Collaboration

This ingestion and transformation pipeline is designed for integration into the shared AutoAtlas project repository.

PostgreSQL storage, SQL analytics, automated tests and continuous integration are in place. Orchestration with Prefect, the Streamlit dashboard and the Docker setup are in place. Deployment to a hosted service is not part of this repository yet.
