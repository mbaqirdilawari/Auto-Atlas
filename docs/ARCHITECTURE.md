# AutoAtlas Architecture

How data moves from three public sources to the comparison dashboard, and which tool does each job. GitHub draws the diagrams below automatically. To export a picture for the report, paste a diagram block into https://mermaid.live.

## The whole system

```mermaid
flowchart LR
    subgraph SOURCES["1. Public data sources"]
        EPA["EPA Fuel Economy<br/>bulk CSV"]
        NHTSA["NHTSA<br/>recalls API, recall file,<br/>complaints"]
        EIA["EIA<br/>weekly gas prices"]
    end

    subgraph PIPELINE["2. Ingest and clean (Python, Polars)"]
        INGEST["ingest_* modules<br/>download, cache, retry"]
        CLEAN["transform, mapping,<br/>merge_recalls"]
        VALIDATE["validate_handoff<br/>quality checks"]
        FILES[("data/processed<br/>cleaned CSV files")]
    end

    subgraph STORE["3. Store and query (PostgreSQL 16)"]
        LOADER["load_postgres<br/>one transaction, upserts"]
        DB[("autoatlas schema<br/>vehicles hub, recalls,<br/>gas_prices, complaints")]
        QUERIES["compare_vehicles<br/>views and functions"]
        RUNLOG[("pipeline_runs<br/>quarantine_rows")]
    end

    subgraph ML["4. Recall Radar (scikit-learn)"]
        FEATURES["features"] --> TRAIN["train"] --> SCORE["score"]
    end

    DASH["5. Streamlit dashboard<br/>compare cars"]

    EPA --> INGEST
    NHTSA --> INGEST
    EIA --> INGEST
    INGEST --> CLEAN --> FILES --> VALIDATE --> LOADER --> DB --> QUERIES --> DASH
    LOADER --> RUNLOG
    DB --> FEATURES
    SCORE -->|recall_risk_scores| DB

    PREFECT{{"Prefect flow<br/>order, retries, checks,<br/>weekly schedule"}}
    PREFECT -.runs.-> INGEST
    PREFECT -.runs.-> LOADER
    PREFECT -.runs.-> FEATURES
    PREFECT -.reads.-> RUNLOG

    CI{{"GitHub Actions CI<br/>tests on every pull request"}}
    CI -.tests.-> PIPELINE
    CI -.tests.-> STORE
```

| Layer | Tool | Where in the repo |
|---|---|---|
| Ingestion | Python, Requests | `src/ingest_*.py` |
| Cleaning and matching | Polars | `src/transform.py`, `src/build_model_mapping.py`, `src/merge_recalls.py` |
| Storage and queries | PostgreSQL 16, SQL | `sql/01_schema.sql`, `sql/02_queries.sql`, `src/load_postgres.py` |
| Machine learning | scikit-learn | `src/ml/` |
| Orchestration | Prefect | `src/flow.py`, `src/flow_steps.py` |
| Testing and CI | Pytest, SQL assertions, GitHub Actions | `tests/`, `.github/workflows/ci.yml` |

## The Prefect flow

Each box is one Prefect task. The flow stops at the first task that fails, so a broken file is never loaded.

```mermaid
flowchart TD
    START(["Flow starts<br/>creates the tables if missing,<br/>adds a 'running' row to pipeline_runs"])

    START --> MODE{"Mode?"}
    MODE -->|local| VALIDATE
    MODE -->|weekly| EIA["Download newest gas prices<br/>3 retries"]
    MODE -->|full| FULL["Download and clean EPA,<br/>NHTSA and EIA again<br/>3 retries on each download"]
    EIA --> VALIDATE
    FULL --> VALIDATE

    VALIDATE["Check the cleaned files"] --> LOAD["Load into PostgreSQL<br/>1 retry"]
    LOAD --> CHECK["Read pipeline_runs:<br/>did the load succeed?"]

    CHECK --> ML{"with_ml?"}
    ML -->|no| DONE
    ML -->|yes| COMPLAINTS["Load complaints"] --> RECALLS["NHTSA recall file<br/>3 retries"] --> FEAT["Build features"] --> TRAIN["Train model"] --> SCORE["Score cars into the database"] --> CHECK2["Read pipeline_runs:<br/>did scoring succeed?"] --> DONE

    DONE(["Flow ends<br/>marks its row 'success' or 'failed',<br/>prints row counts"])
```

| Mode | When to use it | Internet needed |
|---|---|---|
| `local` | Testing, or after cleaning by hand | No |
| `weekly` | The schedule, every Tuesday | Only EIA |
| `full` | Rebuilding everything from scratch | Yes, many NHTSA calls |
