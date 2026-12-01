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

from src.ml.score import (
    TIERS_SQL,
    TRACK_RECORD_COLUMNS,
    blank_unchecked_complaints,
    check_tiers_are_meaningful,
    make_track_record,
    track_record,
)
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


def _tiered(scores):
    df = pl.DataFrame({"cutoff": [dt.date(2026, 11, 12)] * len(scores), "risk_score": scores})
    return assign_tiers(df, "risk_score")


def test_scoring_stops_when_scores_are_too_alike_to_rank():
    with pytest.raises(SystemExit, match="too alike"):
        check_tiers_are_meaningful(_tiered([0.5] * 559))  # every car would be High
    with pytest.raises(SystemExit, match="too alike"):
        check_tiers_are_meaningful(_tiered([0.9] * 200 + list(np.linspace(0.8, 0.1, 359))))
    check_tiers_are_meaningful(_tiered(list(np.round(np.linspace(0.9, 0.1, 559), 3))))  # normal: no error


def test_complaint_signals_are_blank_for_cars_never_checked():
    df = pl.DataFrame(
        {
            "car_id": ["A|X|2024", "B|Y|2024"],
            "complaints_3m": [0, 4],
            "complaints_12m": [0, 9],
            "complaints_12m_rank": [0.1, 0.8],
            "complaint_trend": [0.0, 0.5],
            "top_component_12m": [None, "ENGINE"],
            "top_component_share_12m": [None, 0.4],
        }
    )
    out = blank_unchecked_complaints(df, checked={"B|Y|2024"})
    assert out["complaints_checked"].to_list() == [False, True]
    assert out["complaints_12m"].to_list() == [None, 9]


def test_each_make_gets_its_own_record_and_note():
    bundle = {
        "tier_track_record_by_make": {
            "HONDA": {
                "High": {"rows": 150, "recall_rate": 0.57},
                "Medium": {"rows": 319, "recall_rate": 0.54},
                "Low": {"rows": 313, "recall_rate": 0.63},
                "All": {"rows": 782, "recall_rate": 0.58},
                "status": "not_separated",
                "note": "In 2021\u20132025, the tiers did not separate Honda cars.",
            }
        }
    }
    rec = make_track_record(bundle)
    assert rec["risk_level"].to_list() == ["High", "Medium", "Low"]
    assert rec["make_tier_recalled"].to_list() == [0.57, 0.54, 0.63]
    assert set(rec["make_tier_status"].to_list()) == {"not_separated"}
    with pytest.raises(SystemExit, match="python -m src.ml.train"):
        make_track_record({})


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


def test_the_fixed_model_has_its_own_version():
    from src.ml.train import model_version

    assert model_version("v2_timing", "logistic_C1", "2026-11-12") == "v2.1-logistic_C1-data20261112"
    assert model_version("v0_no_complaints", "logistic_C1", "2026-11-12") == "v0-logistic_C1-data20261112"


@pytest.mark.skipif(not TEST_DATABASE_URL, reason="TEST_DATABASE_URL is not set")
def test_an_old_model_version_never_gives_a_car_a_second_outlook():
    """A database scored by v2 and then v2.1 on the same date shows only v2.1."""
    from src.load_postgres import connect, init_schema

    cars = [f"TESTMAKE|MODEL{i}|2025" for i in range(20)]
    as_of = dt.date(2026, 11, 12)
    with connect(TEST_DATABASE_URL) as conn:
        conn.execute((SQL_DIR / "00_reset.sql").read_text())
        init_schema(conn)
        with conn.cursor() as cur:
            cur.executemany(
                "INSERT INTO autoatlas.vehicles (vehicle_id, make, model, model_year) VALUES (%s, %s, %s, 2025)",
                [(c, *c.split("|")[:2]) for c in cars],
            )
            for version, created, reverse in [
                ("v2-logistic_C1-data20261112", "2026-11-30 10:00", False),
                ("v2.1-logistic_C1-data20261112", "2026-12-01 10:00", True),
            ]:
                cur.executemany(
                    "INSERT INTO autoatlas.recall_risk_scores "
                    "(vehicle_id, as_of_date, risk_score, model_version, created_at) VALUES (%s, %s, %s, %s, %s)",
                    [(c, as_of, (20 - i if reverse else i) / 20, version, created) for i, c in enumerate(cars)],
                )
        tiers = conn.execute(f"SELECT vehicle_id, model_version, risk_level FROM ({TIERS_SQL}) t").fetchall()
        compared = conn.execute(
            "SELECT vehicle_id, risk_model_version FROM autoatlas.compare_vehicles(%s::text[], 'NUS', 12000)",
            (cars,),
        ).fetchall()

    assert sorted(v for v, _, _ in tiers) == sorted(cars)  # one row per car
    assert {m for _, m, _ in tiers} == {"v2.1-logistic_C1-data20261112"}
    assert [lvl for v, _, lvl in sorted(tiers, key=lambda r: cars.index(r[0]))][:3] == ["High"] * 3
    assert len(compared) == len(cars)
    assert {m for _, m in compared} == {"v2.1-logistic_C1-data20261112"}
