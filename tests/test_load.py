"""Tests for the database loader.

The first group needs no database: it checks the reshaping done in
src/build_db_tables.py. The last test is end to end (CSV files -> PostgreSQL
-> the dashboard's comparison query) and runs only when TEST_DATABASE_URL is
set. That database is wiped first, so never point it at real data.
"""

import os
import re
from pathlib import Path

import polars as pl
import pytest

from src.build_db_tables import (
    EIA_REGION_CODES,
    build_all,
    build_gas_prices,
    build_vehicle_and_recall_tables,
    make_vehicle_id,
)

SQL_DIR = Path(__file__).resolve().parents[1] / "sql"


# --- small hand-made inputs -------------------------------------------------
def tiny_vehicles():
    return pl.DataFrame(
        {
            "vehicle_id": [1, 2, 3, 4],
            "make": ["Toyota", "Toyota", "BMW", "BMW"],
            "model": ["RAV4 AWD", "RAV4 Hybrid AWD", "330i xDrive", "M340i"],
            "base_model": ["RAV4", "RAV4", "3 Series", "3 Series"],
            "year": [2021, 2021, 2021, 2021],
            "combined_mpg": [30.0, 40.0, 28.0, 26.0],
            "city_mpg": [27.0, 41.0, 25.0, 23.0],
            "highway_mpg": [34.0, 38.0, 34.0, 32.0],
            "fuel_type": ["Regular Gasoline"] * 2 + ["Premium Gasoline"] * 2,
        }
    )


def tiny_recalls():
    return pl.DataFrame(
        {
            "campaign_number": ["21V001", "21V001", "21V002", "21V003"],
            "make": ["Toyota", "Toyota", "BMW", "BMW"],
            "model": ["RAV4", "RAV4", "330I", "M3"],
            "year": [2021, 2021, 2021, 2021],
            "component": ["FUEL SYSTEM", "ELECTRICAL", "AIR BAGS", "BRAKES"],
            "summary": ["s1", "s1", "s2", "s3"],
            "consequence": ["c1", "c1", "c2", "c3"],
            "remedy": ["r1", "r1", "r2", "r3"],
            "report_date": ["2021-03-01", "2021-03-01", "2021-05-01", "2021-06-01"],
        }
    )


def tiny_tables():
    return build_vehicle_and_recall_tables(tiny_vehicles(), tiny_recalls(), [])


# --- reshaping rules ---------------------------------------------------------
def test_vehicle_id_format():
    assert make_vehicle_id(" Honda ", "cr-v", 2019) == "HONDA|CR-V|2019"


def test_trims_are_grouped_into_one_car():
    tables = tiny_tables()
    variants = tables["epa_variants"]

    assert variants.height == 4  # every EPA configuration is kept
    assert set(variants["vehicle_id"]) == {"TOYOTA|RAV4|2021", "BMW|3 SERIES|2021"}


def test_nhtsa_names_are_translated_to_cars():
    links = tiny_tables()["recall_vehicles"]
    by_campaign = dict(zip(links["campaign_number"], links["vehicle_id"]))

    assert by_campaign["21V001"] == "TOYOTA|RAV4|2021"  # same name as the car
    assert by_campaign["21V002"] == "BMW|3 SERIES|2021"  # '330I' is a 3 Series trim
    # 'M3' must not be confused with 'M340i': it becomes its own NHTSA-only car
    assert by_campaign["21V003"] == "BMW|M3|2021"


def test_nhtsa_only_cars_are_flagged():
    vehicles = tiny_tables()["vehicles"]
    flags = {r["vehicle_id"]: r for r in vehicles.iter_rows(named=True)}

    assert flags["BMW|M3|2021"]["in_epa"] is False
    assert flags["BMW|M3|2021"]["in_nhtsa"] is True
    assert flags["TOYOTA|RAV4|2021"]["in_epa"] is True


def test_a_checked_car_without_recalls_is_still_marked_checked():
    """A lookup that returned nothing is different from no lookup at all."""
    looked_up = pl.DataFrame({"make": ["BMW"], "model": ["3 SERIES"], "year": [2021]})
    no_bmw_recalls = tiny_recalls().filter(pl.col("make") == "Toyota")

    without = build_vehicle_and_recall_tables(tiny_vehicles(), no_bmw_recalls, [])
    with_lookup = build_vehicle_and_recall_tables(
        tiny_vehicles(), no_bmw_recalls, [looked_up]
    )

    def checked(tables):
        row = tables["vehicles"].filter(pl.col("vehicle_id") == "BMW|3 SERIES|2021")
        return row["in_nhtsa"].item()

    assert checked(without) is False
    assert checked(with_lookup) is True


def test_recalls_are_split_into_campaigns_and_links():
    tables = tiny_tables()

    assert tables["recalls"]["campaign_number"].to_list() == [
        "21V001",
        "21V002",
        "21V003",
    ]
    # campaign 21V001 lists two components for the same car
    rav4 = tables["recall_vehicles"].filter(pl.col("campaign_number") == "21V001")
    assert sorted(rav4["component"]) == ["ELECTRICAL", "FUEL SYSTEM"]


def test_gas_prices_get_eia_codes_and_unknown_regions_are_rejected():
    raw = pl.DataFrame(
        {
            "date": ["2026-11-16", "2026-11-16", "2026-11-16"],
            "region": ["U.S.", "Boston, MA", "Atlantis"],
            "fuel_grade": ["Regular", "Premium", "Regular"],
            "price_per_gallon": [3.0, 3.9, 9.99],
        }
    )
    prices, rejected = build_gas_prices(raw)

    assert prices.select("region_code", "product_code").rows() == [
        ("NUS", "EPMR"),
        ("YBOS", "EPMP"),
    ]
    assert rejected["region"].to_list() == ["Atlantis"]


# --- the real processed files -----------------------------------------------
@pytest.fixture(scope="module")
def real():
    tables, rejected = build_all()
    return tables, rejected


def test_real_data_keys_are_unique(real):
    tables, _ = real
    keys = {
        "vehicles": ["vehicle_id"],
        "vehicle_name_map": ["source", "source_make", "source_model", "model_year"],
        "epa_variants": ["epa_id"],
        "recalls": ["campaign_number"],
        "recall_vehicles": ["campaign_number", "vehicle_id", "component"],
        "gas_prices": ["week_date", "region_code", "product_code"],
    }
    for name, cols in keys.items():
        assert tables[name].select(cols).is_duplicated().sum() == 0, name


def test_real_data_references_resolve(real):
    """Every foreign key points at a row that exists."""
    tables, _ = real
    cars = set(tables["vehicles"]["vehicle_id"])
    campaigns = set(tables["recalls"]["campaign_number"])

    assert set(tables["epa_variants"]["vehicle_id"]) <= cars
    assert set(tables["vehicle_name_map"]["vehicle_id"]) <= cars
    assert set(tables["recall_vehicles"]["vehicle_id"]) <= cars
    assert set(tables["recall_vehicles"]["campaign_number"]) == campaigns


def test_real_data_matches_schema_rules(real):
    tables, rejected = real
    vehicles = tables["vehicles"]
    pattern = re.compile(r"^[^|]+\|[^|]+\|\d{4}$")

    for row in vehicles.iter_rows(named=True):
        assert pattern.match(row["vehicle_id"])
        assert row["vehicle_id"] == make_vehicle_id(
            row["make"], row["model"], row["model_year"]
        )
    # nothing lost: every EPA configuration and every price row is loaded
    assert (
        tables["epa_variants"].height
        == pl.read_csv("data/processed/vehicles_clean.csv").height
    )
    assert rejected.height == 0
    assert set(tables["gas_prices"]["region_code"]) <= set(EIA_REGION_CODES.values())


# --- end to end: CSV -> PostgreSQL -> dashboard query -----------------------
TEST_DATABASE_URL = os.environ.get("TEST_DATABASE_URL")


@pytest.mark.skipif(not TEST_DATABASE_URL, reason="TEST_DATABASE_URL is not set")
def test_end_to_end_load(real):
    from src.load_postgres import connect, init_schema, load

    tables, _ = real

    def count(conn, table):
        return conn.execute(f"SELECT count(*) FROM autoatlas.{table}").fetchone()[0]

    with connect(TEST_DATABASE_URL) as conn:
        conn.execute((SQL_DIR / "00_reset.sql").read_text())
        init_schema(conn)

        load(conn)
        first = {name: count(conn, name) for name in tables}
        assert first == {name: df.height for name, df in tables.items()}

        # Running it again must not add, remove or duplicate anything.
        load(conn)
        assert {name: count(conn, name) for name in tables} == first

        runs = conn.execute(
            "SELECT status, rows_loaded FROM autoatlas.pipeline_runs ORDER BY run_id"
        ).fetchall()
        assert [r[0] for r in runs] == ["success", "success"]
        assert runs[0][1] == sum(first.values())

        # The dashboard's query returns a fuel cost from the latest U.S. price.
        car = "TOYOTA|RAV4|2021"
        row = conn.execute(
            "SELECT n_variants, avg_annual_fuel_cost, gas_price_week, recall_count "
            "FROM autoatlas.compare_vehicles(ARRAY[%s], 'NUS', 12000)",
            (car,),
        ).fetchone()
        assert row is not None
        n_variants, avg_cost, price_week, recall_count = row
        assert n_variants >= 1
        assert 300 < avg_cost < 5000
        assert price_week == tables["gas_prices"]["week_date"].max()
        assert recall_count >= 0
