"""The plan for the Prefect flow: which steps run, in which order.

This file has no Prefect code in it, so the plan can be tested quickly
without starting Prefect (see tests/test_flow.py). src/flow.py reads the plan
and runs each step as a Prefect task.

Each step is a small dictionary:

    name      the name shown in the Prefect logs and dashboard
    module    the Python module to run, as in `python -m <module>`
    args      extra command-line arguments for that module
    retries   how many times Prefect tries again if the step fails.
              Steps that call a government website get 3 retries, because
              those websites sometimes time out. Steps that only read and
              write local files get 0, because running them again would
              fail the same way.
    logs_as   the flow_name the step writes to autoatlas.pipeline_runs,
              or None if it does not write there. The flow reads that row
              afterwards to confirm the step really succeeded.

The modes:

    local   No downloads. Check the files already in data/processed, then
            load them into PostgreSQL. Works with no internet connection.
    weekly  Download the newest gas prices (the only data that changes
            every week), then check and load. This is what the schedule runs.
    full    Download and clean everything again, then load. The same steps
            as src/pipeline.py, so it is slow: it calls the NHTSA website
            many times.

with_ml=True adds the Recall Radar steps. The complete NHTSA recall file
(recalls_flat.csv) is fetched first, before the files are checked and
loaded, because the loader's recall tables are built from it too; that way
the database and the model always read the same copy. After the load come
complaints, then the model's features, training and scores.
"""

from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
PROCESSED_DIR = PROJECT_ROOT / "data" / "processed"

MODES = ("local", "weekly", "full")

# How long Prefect waits before trying a failed step again, in seconds.
RETRY_DELAY_SECONDS = 60
WEB_RETRIES = 3


def step(name, module, args=None, retries=0, logs_as=None):
    """Build one step of the plan."""
    return {
        "name": name,
        "module": module,
        "args": list(args or []),
        "retries": retries,
        "logs_as": logs_as,
    }


# A special step with no module: before the expanded recall lookups run,
# src/pipeline.py saves a copy of the first (pilot) recall file. The flow
# does the same, so the full mode matches the existing pipeline exactly.
KEEP_PILOT_COPY = step("keep-pilot-recalls-copy", None)

# 1. Check the cleaned files before anything is loaded.
VALIDATE = step("validate-processed-files", "src.validate_handoff")

# 2. Load the cleaned files into PostgreSQL. --init creates or updates the
#    schema first. Both are safe to run again. One retry, in case the
#    database was briefly unavailable.
LOAD = step(
    "load-postgres",
    "src.load_postgres",
    args=["--init"],
    retries=1,
    logs_as="load_postgres",
)

# The same order as src/pipeline.py. tests/test_flow.py checks that these
# two lists stay the same.
FULL_INGEST_STEPS = [
    step("ingest-epa", "src.ingest_epa", retries=WEB_RETRIES),
    step("clean-epa", "src.transform"),
    step("inspect-nhtsa-models", "src.inspect_nhtsa_models", retries=WEB_RETRIES),
    step("build-model-mapping", "src.build_model_mapping"),
    step("prepare-recall-targets", "src.prepare_recall_targets"),
    step("ingest-nhtsa-recalls-pilot", "src.ingest_nhtsa", retries=WEB_RETRIES),
    KEEP_PILOT_COPY,
    step(
        "ingest-nhtsa-recalls-expanded",
        "src.ingest_nhtsa_targets",
        retries=WEB_RETRIES,
    ),
    step("merge-recalls", "src.merge_recalls"),
    # --refresh makes the EIA step download a new workbook. Without it, the
    # step reuses the workbook saved last time, and the prices never change.
    step(
        "ingest-eia-gas-prices",
        "src.ingest_eia",
        args=["--refresh"],
        retries=WEB_RETRIES,
    ),
]

WEEKLY_INGEST_STEPS = [
    step(
        "ingest-eia-gas-prices",
        "src.ingest_eia",
        args=["--refresh"],
        retries=WEB_RETRIES,
    ),
]


def recall_file_step(download):
    """Fetch NHTSA's complete recall file (recalls_flat.csv).

    It runs before the load: src.build_db_tables builds the recall tables
    from this file, and the model reads the same file, so every car's recall
    count in the database equals the model's. download=False reuses the
    NHTSA recall file saved last time, so the local mode never needs the
    internet.
    """
    return step(
        "ingest-nhtsa-recalls-flat",
        "src.ingest_nhtsa_recalls_flat",
        args=["--refresh"] if download else [],
        retries=WEB_RETRIES,
    )


def ml_steps():
    """The Recall Radar steps that run after the load, in the order Shahad
    gave for the flow (the recall file itself is fetched before the load)."""
    return [
        step(
            "load-complaints",
            "src.load_complaints",
            logs_as="load_complaints",
        ),
        step("build-ml-features", "src.ml.features"),
        step("train-recall-radar", "src.ml.train"),
        step(
            "score-recall-radar",
            "src.ml.score",
            args=["--to-db"],
            logs_as="recall_radar_score",
        ),
    ]


def plan_steps(mode="local", with_ml=False):
    """Return the list of steps for one flow run, in order."""
    if mode not in MODES:
        raise ValueError(f"Unknown mode '{mode}'. Choose one of: {', '.join(MODES)}")

    if mode == "full":
        steps = list(FULL_INGEST_STEPS)
    elif mode == "weekly":
        steps = list(WEEKLY_INGEST_STEPS)
    else:
        steps = []

    if with_ml:
        steps.append(recall_file_step(download=(mode != "local")))

    steps += [VALIDATE, LOAD]

    if with_ml:
        steps += ml_steps()

    return steps
