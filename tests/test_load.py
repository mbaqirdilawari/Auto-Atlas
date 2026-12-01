"""Tests for the database loader.

The first group needs no database: it checks the reshaping done in
src/build_db_tables.py. The last test is end to end (CSV files -> PostgreSQL
-> the dashboard's comparison query) and runs only when TEST_DATABASE_URL is
set. That database is wiped first, so never point it at real data.

Recalls come from recalls_flat.csv and are linked to cars by Recall Radar's
own linking, so the database's recall count for every car must equal the
model's (checked on the built tables and again in PostgreSQL).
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
from src.ml.data import load_inputs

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
    """Rows shaped like recalls_flat.csv."""
    return pl.DataFrame(
        {
            "campaign_number": ["21V001", "21V001", "21V002", "21V003", "21V004"],
            "make": ["Toyota", "Toyota", "BMW", "BMW", "Toyota"],
            "model": ["RAV4", "RAV4", "330I", "M3", "redundant RAV4"],
            "year": [2021, 2021, 2021, 2021, 2021],
            "component": ["FUEL SYSTEM", "ELECTRICAL", "AIR BAGS", "BRAKES", "WHEELS"],
            "report_date": [
                "2021-03-01",
                "2021-03-01",
                "2021-05-01",
                "2021-06-01",
                "2021-07-01",
            ],
            "vehicles_affected": [120000, 120000, 37, 5000, 800],
            "influenced_by": ["MFR", "MFR", "ODI", "MFR", "MFR"],
            "summary": ["s1", "s1", "s2", "s3", "s4"],
            "consequence": ["c1", "c1", "c2", "c3", "c4"],
            "remedy": ["r1", "r1", "r2", "r3", "r4"],
        }
    )


def tiny_tables(recalls=None):
    tables, _ = build_vehicle_and_recall_tables(
        tiny_vehicles(), tiny_recalls() if recalls is None else recalls
    )
    return tables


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
    assert by_campaign["21V004"] == "TOYOTA|RAV4|2021"  # 'redundant ' prefix removed
    # 'M3' must not be confused with 'M340i': it fits no car
    assert "21V003" not in by_campaign


def test_names_that_fit_no_car_are_returned_for_quarantine():
    tables, unmatched = build_vehicle_and_recall_tables(tiny_vehicles(), tiny_recalls())

    assert unmatched.rows() == [("BMW", "M3", 2021, 1)]
    # no car is made up for it, and its campaign reached no car
    assert set(tables["vehicles"]["vehicle_id"]) == {"BMW|3 SERIES|2021", "TOYOTA|RAV4|2021"}
    assert "21V003" not in tables["recalls"]["campaign_number"].to_list()
    assert tables["vehicles"]["in_epa"].all()


def test_every_car_is_checked_and_a_car_without_recalls_has_none():
    """The bulk file covers every make and year, so no recalls means 0, not unknown."""
    no_bmw_recalls = tiny_recalls().filter(pl.col("make") == "Toyota")
    tables = tiny_tables(no_bmw_recalls)

    assert tables["vehicles"]["in_nhtsa"].all()
    assert "BMW|3 SERIES|2021" not in set(tables["recall_vehicles"]["vehicle_id"])


def test_alias_file_names_are_linked_and_labelled():
    """data/reference/model_aliases.csv: BMW's '340I' is EPA's 3 Series."""
    recalls = tiny_recalls().with_columns(pl.lit("340I").alias("model"))
    tables = tiny_tables(recalls.filter(pl.col("make") == "BMW"))
    name_map = tables["vehicle_name_map"].filter(pl.col("source") == "NHTSA_RECALLS")

    assert name_map.select("source_model", "vehicle_id", "match_method").rows() == [
        ("340I", "BMW|3 SERIES|2021", "alias")
    ]


def test_recalls_are_split_into_campaigns_and_links():
    tables = tiny_tables()

    assert tables["recalls"]["campaign_number"].to_list() == [
        "21V001",
        "21V002",
        "21V004",
    ]
    # campaign size and who started it come from the bulk file
    first = tables["recalls"].row(0, named=True)
    assert first["vehicles_affected"] == 120000
    assert first["influenced_by"] == "MFR"
    assert tables["recalls"]["influenced_by"].to_list()[1] == "ODI"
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
    tables, rejected, _ = build_all()
    return tables, rejected


@pytest.fixture(scope="module")
def model_inputs():
    return load_inputs()


@pytest.fixture(scope="module")
def model_recall_counts(model_inputs):
    """{car_id: campaigns} from Recall Radar's linked recall data."""
    events = model_inputs["recalls"]
    counts = events.group_by("car_id").agg(pl.col("campaign_number").n_unique().alias("n"))
    return dict(counts.iter_rows())


@pytest.fixture(scope="module")
def model_complaint_counts(model_inputs):
    """{car_id: complaints (ODI numbers)} from Recall Radar's linked complaint data."""
    events = model_inputs["complaints"]
    counts = events.group_by("car_id").agg(pl.col("odi_number").n_unique().alias("n"))
    return dict(counts.iter_rows())


def complaint_rows_for_db(car_ids):
    """What src.load_complaints would write, built without a database."""
    from src.load_complaints import COMPLAINTS_FILE, build_complaint_tables, match_names

    complaints = pl.read_csv(COMPLAINTS_FILE, try_parse_dates=True)
    vehicles_clean = pl.read_csv("data/processed/vehicles_clean.csv")
    names = match_names(complaints, vehicles_clean, set(car_ids))
    rows, _, _, _ = build_complaint_tables(complaints, names)
    return rows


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
    # every car was looked up, and every campaign has its size and source
    assert vehicles["in_nhtsa"].all()
    assert tables["recalls"]["vehicles_affected"].null_count() == 0
    assert tables["recalls"]["influenced_by"].null_count() == 0
    assert (tables["recalls"]["vehicles_affected"] >= 0).all()


def test_real_complaint_counts_equal_the_models(real, model_complaint_counts):
    """Every car: complaints the complaints loader links == complaints Recall Radar links."""
    tables, _ = real
    rows = complaint_rows_for_db(tables["vehicles"]["vehicle_id"])
    db_counts = dict(rows.group_by("vehicle_id").agg(pl.col("odi_number").n_unique()).iter_rows())
    for car in tables["vehicles"]["vehicle_id"]:
        assert db_counts.get(car, 0) == model_complaint_counts.get(car, 0), car


def test_real_recall_counts_equal_the_models(real, model_recall_counts):
    """Every car: campaigns in recall_vehicles == campaigns Recall Radar links."""
    tables, _ = real
    links = tables["recall_vehicles"]
    db_counts = dict(
        links.group_by("vehicle_id")
        .agg(pl.col("campaign_number").n_unique())
        .iter_rows()
    )
    for car in tables["vehicles"]["vehicle_id"]:
        assert db_counts.get(car, 0) == model_recall_counts.get(car, 0), car


# NHTSA names in recalls_flat.csv that are plug-in or electric versions of a
# gasoline car. EPA's data has no such trims, so none may link to a car.
PLUG_IN_RECALL_NAMES = [
    ("Toyota", "RAV4 PRIME", 2021),
    ("Toyota", "RAV4 PLUG-IN HYBRID", 2025),
    ("Toyota", "PRIUS PRIME", 2020),
    ("Toyota", "PRIUS PLUG-IN HYBRID", 2025),
    ("Lexus", "NX PLUG-IN HYBRID", 2022),
    ("Lexus", "RX PLUG-IN HYBRID", 2024),
    ("Lexus", "TX PLUG-IN HYBRID", 2024),
    ("Porsche", "CAYENNE E-HYBRID", 2021),
    ("Porsche", "CAYENNE TURBO S HYB COUPE", 2020),
    ("Porsche", "PANAMERA 4 E-HYBRID", 2021),
    ("Porsche", "MACAN ELECTRIC", 2024),
    ("Audi", "Q8 E-TRON", 2024),
    ("Audi", "RS E-TRON GT", 2022),
    ("Audi", "A6 SPORTBACK E-TRON", 2025),
    ("Audi", "A7 E", 2022),
    ("Mercedes-Benz", "AMG GT 63 S E COUPE", 2023),
    ("Honda", "CR-V FUEL CELL EV", 2025),
]
GASOLINE_RECALL_NAMES = [
    ("Mercedes-Benz", "E 350", 2021, "MERCEDES-BENZ|E-CLASS|2021"),
    ("Mercedes-Benz", "E 450 4MATIC", 2024, "MERCEDES-BENZ|E-CLASS|2024"),
    ("Mercedes-Benz", "E 450 4MATIC ALL-TERRAIN", 2024, "MERCEDES-BENZ|E-CLASS|2024"),
    ("Toyota", "RAV4", 2021, "TOYOTA|RAV4|2021"),
    ("Toyota", "CAMRY HYBRID", 2021, "TOYOTA|CAMRY|2021"),
]


def test_real_plug_in_names_are_quarantined_not_linked():
    tables, _, unmatched = build_all()
    flat = pl.read_csv("data/processed/recalls_flat.csv")
    in_file = set(flat.select("make", "model", "year").iter_rows())
    quarantined = set(unmatched.select("make", "model", "year").iter_rows())
    name_map = tables["vehicle_name_map"].filter(pl.col("source") == "NHTSA_RECALLS")
    mapped = {
        (m, n, y): car
        for m, n, y, car in name_map.select(
            "source_make", "source_model", "model_year", "vehicle_id"
        ).iter_rows()
    }

    for name in PLUG_IN_RECALL_NAMES:
        assert name in in_file, name
        assert name in quarantined, name
        assert name not in mapped, name
    for make, model, year, car in GASOLINE_RECALL_NAMES:
        assert mapped.get((make, model, year)) == car, model


def test_real_2021_rav4_has_only_its_own_recall(real):
    """Its other 4 recalls (20V698000, 22V239000, 23V041000, 23V478000) are RAV4 Prime only."""
    tables, _ = real
    rav4 = tables["recall_vehicles"].filter(pl.col("vehicle_id") == "TOYOTA|RAV4|2021")
    assert rav4["campaign_number"].unique().to_list() == ["23V865000"]


# --- end to end: CSV -> PostgreSQL -> dashboard query -----------------------
TEST_DATABASE_URL = os.environ.get("TEST_DATABASE_URL")


@pytest.mark.skipif(not TEST_DATABASE_URL, reason="TEST_DATABASE_URL is not set")
def test_end_to_end_load(real, model_recall_counts, model_complaint_counts):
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

        # Every car's recall count in PostgreSQL equals the model's count.
        db_counts = dict(
            conn.execute(
                "SELECT vehicle_id, recall_count FROM autoatlas.v_recall_summary"
            ).fetchall()
        )
        assert set(db_counts) == set(tables["vehicles"]["vehicle_id"])
        for car, n in db_counts.items():
            assert n == model_recall_counts.get(car, 0), car

        # Every car's complaint count in PostgreSQL equals the model's.
        from src.load_complaints import COMPLAINTS_FILE, load_complaints

        load_complaints(
            conn,
            pl.read_csv(COMPLAINTS_FILE, try_parse_dates=True),
            pl.read_csv("data/processed/vehicles_clean.csv"),
        )
        db_complaints = dict(
            conn.execute(
                "SELECT vehicle_id, count(DISTINCT odi_number) FROM autoatlas.complaints "
                "GROUP BY vehicle_id"
            ).fetchall()
        )
        for car in tables["vehicles"]["vehicle_id"]:
            assert db_complaints.get(car, 0) == model_complaint_counts.get(car, 0), car

        # Names that fit no car are quarantined, not lost.
        _, _, unmatched = build_all()
        quarantined = conn.execute(
            "SELECT count(DISTINCT raw_record) FROM autoatlas.quarantine_rows "
            "WHERE source = 'NHTSA_RECALLS' AND reason = 'no_matching_vehicle'"
        ).fetchone()[0]
        assert quarantined == unmatched.height

        # The dashboard's query returns a fuel cost from the latest U.S. price.
        car = "TOYOTA|RAV4|2021"
        row = conn.execute(
            "SELECT n_variants, avg_annual_fuel_cost, gas_price_week, recall_count, "
            "recalls_checked FROM autoatlas.compare_vehicles(ARRAY[%s], 'NUS', 12000)",
            (car,),
        ).fetchone()
        assert row is not None
        n_variants, avg_cost, price_week, recall_count, checked = row
        assert n_variants >= 1
        assert 300 < avg_cost < 5000
        assert price_week == tables["gas_prices"]["week_date"].max()
        assert recall_count == model_recall_counts.get(car, 0)
        assert checked is True
