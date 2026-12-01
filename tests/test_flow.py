"""Tests for the Prefect flow.

Most tests check the plan in src/flow_steps.py: which steps run and in which
order. They need no database and no Prefect, so they run in milliseconds.

The last test runs the real flow end to end (local mode: check the files,
load them into PostgreSQL, read the run log). It runs only when
TEST_DATABASE_URL is set, like the end-to-end test in tests/test_load.py,
so never point that variable at real data.
"""

import os
import re
from pathlib import Path

import pytest

from src.flow_steps import MODES, PROJECT_ROOT, plan_steps

SRC_DIR = PROJECT_ROOT / "src"
ML_MODULES = {
    "src.load_complaints",
    "src.ingest_nhtsa_recalls_flat",
    "src.ml.features",
    "src.ml.train",
    "src.ml.score",
}


def modules(steps):
    return [s["module"] for s in steps if s["module"] is not None]


def position(steps, module):
    return modules(steps).index(module)


# --- the order of the steps -------------------------------------------------
@pytest.mark.parametrize("mode", MODES)
def test_files_are_checked_before_they_are_loaded(mode):
    steps = plan_steps(mode)
    assert position(steps, "src.validate_handoff") < position(steps, "src.load_postgres")


@pytest.mark.parametrize("mode", MODES)
def test_load_comes_after_every_download_and_cleaning_step(mode):
    steps = plan_steps(mode)
    load_at = position(steps, "src.load_postgres")
    assert load_at == len(modules(steps)) - 1


def test_full_mode_matches_the_existing_pipeline():
    """The full mode must run the same modules, in the same order, as
    src/pipeline.py. If someone adds a step there, this test reminds them
    to add it to the flow too."""
    pipeline_code = (SRC_DIR / "pipeline.py").read_text()
    body = pipeline_code.split("def run_pipeline")[1]
    full_run = body.split("if check_only:")[1].split("return", 1)[1]
    expected = re.findall(r'run_module\("([\w.]+)"\)', full_run)

    assert modules(plan_steps("full")) == expected + ["src.load_postgres"]


# --- what each mode does and does not do ------------------------------------
def test_local_mode_needs_no_internet():
    steps = plan_steps("local")
    assert modules(steps) == ["src.validate_handoff", "src.load_postgres"]
    assert all(s["retries"] <= 1 for s in steps)


def test_weekly_mode_only_downloads_gas_prices():
    steps = plan_steps("weekly")
    downloads = [s for s in steps if s["retries"] > 1]
    assert [s["module"] for s in downloads] == ["src.ingest_eia"]
    assert not any("nhtsa" in m or "epa" in m for m in modules(steps))


@pytest.mark.parametrize("mode", ["weekly", "full"])
def test_gas_prices_are_downloaded_fresh(mode):
    """Without --refresh, src.ingest_eia reuses last week's workbook."""
    eia = [s for s in plan_steps(mode) if s["module"] == "src.ingest_eia"]
    assert len(eia) == 1
    assert "--refresh" in eia[0]["args"]


def test_steps_that_call_websites_have_retries():
    web_modules = {
        "src.ingest_epa",
        "src.inspect_nhtsa_models",
        "src.ingest_nhtsa",
        "src.ingest_nhtsa_targets",
        "src.ingest_eia",
        "src.ingest_nhtsa_recalls_flat",
    }
    for s in plan_steps("full", with_ml=True):
        if s["module"] in web_modules:
            assert s["retries"] >= 3, s["name"]


def test_load_is_checked_in_the_run_log():
    load = [s for s in plan_steps("local") if s["module"] == "src.load_postgres"][0]
    assert load["logs_as"] == "load_postgres"
    assert "--init" in load["args"]


def test_no_step_ever_resets_the_database():
    for mode in MODES:
        for s in plan_steps(mode, with_ml=True):
            text = " ".join([s["name"], s["module"] or "", *s["args"]])
            assert "reset" not in text.lower()


def test_unknown_mode_is_refused():
    with pytest.raises(ValueError):
        plan_steps("monthly")


# --- the Recall Radar steps -------------------------------------------------
def test_ml_steps_run_after_the_load_in_the_agreed_order():
    steps = plan_steps("local", with_ml=True)
    after_load = modules(steps)[position(steps, "src.load_postgres") + 1:]
    assert after_load == [
        "src.load_complaints",
        "src.ml.features",
        "src.ml.train",
        "src.ml.score",
    ]


@pytest.mark.parametrize("mode", MODES)
def test_recall_file_is_fetched_before_it_is_checked_and_loaded(mode):
    """The loader and the model must read the same recalls_flat.csv, so the
    file is fetched before the load, never after it."""
    steps = plan_steps(mode, with_ml=True)
    flat_at = position(steps, "src.ingest_nhtsa_recalls_flat")
    assert flat_at < position(steps, "src.validate_handoff")
    assert modules(steps).count("src.ingest_nhtsa_recalls_flat") == 1


@pytest.mark.parametrize("mode", ["weekly", "full"])
def test_recall_file_is_downloaded_fresh_when_the_mode_downloads(mode):
    flat = [
        s for s in plan_steps(mode, with_ml=True)
        if s["module"] == "src.ingest_nhtsa_recalls_flat"
    ][0]
    assert "--refresh" in flat["args"]


def test_ml_scores_are_saved_to_the_database_and_checked():
    score = [s for s in plan_steps("local", with_ml=True) if s["module"] == "src.ml.score"][0]
    assert "--to-db" in score["args"]
    assert score["logs_as"] == "recall_radar_score"


def test_local_mode_with_ml_reuses_the_saved_recall_file():
    flat = [
        s for s in plan_steps("local", with_ml=True)
        if s["module"] == "src.ingest_nhtsa_recalls_flat"
    ][0]
    assert "--refresh" not in flat["args"]


def test_ml_steps_are_left_out_unless_asked_for():
    for mode in MODES:
        assert not ML_MODULES & set(modules(plan_steps(mode)))


# --- every module in the plan exists ----------------------------------------
def test_every_planned_module_exists():
    for mode in MODES:
        for module in modules(plan_steps(mode)):
            path = PROJECT_ROOT / Path(*module.split(".")).with_suffix(".py")
            assert path.exists(), f"{module} is in the flow but {path} is missing"


# --- end to end: the real flow against a test database ----------------------
@pytest.mark.skipif(
    not os.environ.get("TEST_DATABASE_URL"),
    reason="set TEST_DATABASE_URL to run the end-to-end flow test",
)
def test_flow_end_to_end(monkeypatch):
    pytest.importorskip("prefect")
    import psycopg
    from prefect.testing.utilities import prefect_test_harness

    from src.flow import FLOW_NAME, autoatlas_flow

    url = os.environ["TEST_DATABASE_URL"]
    monkeypatch.setenv("DATABASE_URL", url)

    with prefect_test_harness():
        result = autoatlas_flow(mode="local")

    assert result["status"] == "success"
    assert result["counts"]["vehicles"] > 0
    assert result["counts"]["gas_prices"] > 0

    with psycopg.connect(url) as conn:
        status = conn.execute(
            "SELECT status FROM autoatlas.pipeline_runs WHERE run_id = %s",
            (result["run_id"],),
        ).fetchone()[0]
        flow_name = conn.execute(
            "SELECT flow_name FROM autoatlas.pipeline_runs WHERE run_id = %s",
            (result["run_id"],),
        ).fetchone()[0]
    assert status == "success"
    assert flow_name == FLOW_NAME
