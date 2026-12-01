"""Tests for src/ml/score.py: the tier track record, and the database query
the dashboard uses to turn stored scores into tiers.

The database test runs only when TEST_DATABASE_URL is set. That database is
wiped first, so never point it at real data.
"""

import datetime as dt
import os
from pathlib import Path

import numpy as np
import polars as pl
import pytest

from src.ml.score import TIERS_SQL, TRACK_RECORD_COLUMNS, track_record
from src.ml.train import assign_tiers

SQL_DIR = Path(__file__).resolve().parents[1] / "sql"
TEST_DATABASE_URL = os.environ.get("TEST_DATABASE_URL")

SUMMARY = {
    "years": [2021, 2022, 2023, 2024, 2025],
    "High": {"lowest": 0.61, "highest": 0.77, "average": 0.68},
    "Medium": {"lowest": 0.38, "highest": 0.63, "average": 0.54},
    "Low": {"lowest": 0.18, "highest": 0.38, "average": 0.30},
    "All cars": {"lowest": 0.32, "highest": 0.52, "average": 0.44},
    "in_order_every_year": True,
}


def test_track_record_has_one_row_per_tier_plus_all_cars():
    record = track_record({"tier_summary": SUMMARY})
    assert record["risk_level"].to_list() == ["High", "Medium", "Low", "All cars"]
    high = record.row(0, named=True)
    assert high[TRACK_RECORD_COLUMNS["lowest"]] == 0.61
    assert high[TRACK_RECORD_COLUMNS["highest"]] == 0.77
    assert high["backtest_years"] == "2021-2025"


def test_an_old_model_file_without_a_track_record_is_refused():
    with pytest.raises(SystemExit, match="python -m src.ml.train"):
        track_record({})


@pytest.mark.skipif(not TEST_DATABASE_URL, reason="TEST_DATABASE_URL is not set")
def test_database_tiers_match_the_tiers_the_track_record_was_measured_with():
    from src.load_postgres import connect, init_schema

    rng = np.random.default_rng(0)
    cars = [f"TESTMAKE|MODEL{i}|2025" for i in range(40)]
    scores = np.round(rng.uniform(0, 1, 40), 3)
    scores[5] = scores[6]  # a tie
    as_of = dt.date(2026, 11, 12)
    expected = assign_tiers(
        pl.DataFrame({"vehicle_id": cars, "cutoff": [as_of] * 40, "risk_score": scores}), "risk_score"
    )

    with connect(TEST_DATABASE_URL) as conn:
        conn.execute((SQL_DIR / "00_reset.sql").read_text())
        init_schema(conn)
        with conn.cursor() as cur:
            cur.executemany(
                "INSERT INTO autoatlas.vehicles (vehicle_id, make, model, model_year) VALUES (%s, %s, %s, 2025)",
                [(c, *c.split("|")[:2]) for c in cars],
            )
            cur.executemany(
                "INSERT INTO autoatlas.recall_risk_scores (vehicle_id, as_of_date, risk_score, model_version) "
                "VALUES (%s, %s, %s, 'test')",
                [(c, as_of, float(s)) for c, s in zip(cars, scores)],
            )
        rows = conn.execute(f"SELECT vehicle_id, share_scored_higher, risk_level FROM ({TIERS_SQL}) t").fetchall()

    got = {v: (float(share), level) for v, share, level in rows}
    for v, share, level in expected.select("vehicle_id", "share_scored_higher", "risk_level").iter_rows():
        assert got[v] == (share, level)
