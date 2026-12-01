"""Tests for the NHTSA complaints download and load.

No network: the API records below are shaped like real responses from
https://api.nhtsa.gov/complaints/complaintsByVehicle. The last test loads into
PostgreSQL and runs only when TEST_DATABASE_URL is set (it wipes that database
first, like test_load.py, so never point it at real data).
"""

import datetime as dt
import os
from pathlib import Path

import polars as pl
import pytest

from src.build_db_tables import _build_lookup
from src.ingest_nhtsa_complaints import (
    clean_complaints,
    complaint_rows,
    split_components,
)
from src.load_complaints import (
    build_complaint_tables,
    complaint_id,
    match_name,
    match_names,
)

SQL_DIR = Path(__file__).resolve().parents[1] / "sql"
PROCESSED_DIR = Path(__file__).resolve().parents[1] / "data" / "processed"


def api_record(
    odi,
    components,
    filed="03/15/2022",
    crash=False,
    fire=False,
    cars=(("TOYOTA", "RAV4", "2021"),),
):
    """One complaint as the API returns it (summary shortened)."""
    return {
        "odiNumber": odi,
        "manufacturer": "Toyota Motor Corporation",
        "crash": crash,
        "fire": fire,
        "numberOfInjuries": 1 if crash else 0,
        "numberOfDeaths": 0,
        "dateOfIncident": "01/02/2022",
        "dateComplaintFiled": filed,
        "vin": "2T3P1RFV0MW",
        "components": components,
        "summary": "THE CONTACT OWNS A 2021 TOYOTA RAV4. ...",
        "products": [
            {
                "type": "Vehicle",
                "productYear": year,
                "productMake": make,
                "productModel": model,
                "manufacturer": "Toyota Motor Corporation",
            }
            for make, model, year in cars
        ],
    }


# --- download: parsing the API ---------------------------------------------
def test_split_components_keeps_names_that_contain_a_comma():
    assert split_components("STEERING,SERVICE BRAKES,ENGINE") == [
        "STEERING",
        "SERVICE BRAKES",
        "ENGINE",
    ]
    assert split_components("SERVICE BRAKES, HYDRAULIC,FORWARD COLLISION AVOIDANCE") == [
        "SERVICE BRAKES, HYDRAULIC",
        "FORWARD COLLISION AVOIDANCE",
    ]
    assert split_components("FUEL SYSTEM, GASOLINE,AIR BAGS,ELECTRICAL SYSTEM") == [
        "FUEL SYSTEM, GASOLINE",
        "AIR BAGS",
        "ELECTRICAL SYSTEM",
    ]
    assert split_components("ENGINE,ENGINE") == ["ENGINE"]
    assert split_components("") == [None]
    assert split_components(None) == [None]


def test_complaint_rows_one_row_per_component():
    record = api_record(11450001, "SUSPENSION,TIRES", crash=True)
    rows = complaint_rows(record, "Toyota", "RAV4", 2021)

    assert [r["component"] for r in rows] == ["SUSPENSION", "TIRES"]
    assert {r["odi_number"] for r in rows} == {11450001}
    assert all(r["crash"] and not r["fire"] and r["injuries"] == 1 for r in rows)
    assert rows[0]["received_date_raw"] == "03/15/2022"


def test_complaint_rows_use_the_car_the_complaint_names():
    # Asking for 'A3 CABRIOLET' returns complaints NHTSA recorded as 'A3'.
    alias = api_record(5, "AIR BAGS", cars=[("AUDI", "A3", "2020")])
    assert {r["model"] for r in complaint_rows(alias, "Audi", "A3 CABRIOLET", 2020)} == {"A3"}

    # One complaint about two cars: both are kept; other years are left to
    # their own lookups; other items (tires, equipment) are ignored.
    two = api_record(
        6,
        "ENGINE",
        cars=[("AUDI", "A3", "2025"), ("AUDI", "A4", "2025"), ("AUDI", "A4", "2019")],
    )
    two["products"].append({"type": "Tire", "productMake": "MICHELIN"})
    assert [r["model"] for r in complaint_rows(two, "Audi", "A3", 2025)] == ["A3", "A4"]

    # No usable product: fall back to the looked-up name.
    none = api_record(7, "ENGINE", cars=[])
    assert [r["model"] for r in complaint_rows(none, "Audi", "A3", 2020)] == ["A3"]


def test_the_same_complaint_from_two_lookups_is_kept_once():
    record = api_record(8, "AIR BAGS", cars=[("AUDI", "A3", "2020")])
    rows = complaint_rows(record, "Audi", "A3", 2020)
    rows += complaint_rows(record, "Audi", "A3 CABRIOLET", 2020)
    assert clean_complaints(rows).height == 1


def test_complaint_rows_skips_a_record_without_an_odi_number():
    record = api_record(None, "ENGINE")
    assert complaint_rows(record, "Toyota", "RAV4", 2021) == []


def test_clean_complaints_parses_month_first_dates_and_drops_repeats():
    rows = complaint_rows(api_record(1, "ENGINE", filed="12/31/2021"), "Toyota", "RAV4", 2021)
    rows += rows  # the same complaint seen twice
    rows += complaint_rows(api_record(2, "ENGINE", filed="not a date"), "Toyota", "RAV4", 2021)

    df = clean_complaints(rows)

    assert df.height == 2
    first = df.filter(pl.col("odi_number") == 1).row(0, named=True)
    assert first["received_date"] == dt.date(2021, 12, 31)  # month first
    assert first["incident_date"] == dt.date(2022, 1, 2)
    assert df.filter(pl.col("odi_number") == 2)["received_date"].null_count() == 1
    assert "summary" not in df.columns  # complaint text stays in the raw cache


# --- load: ids and name matching -------------------------------------------
def test_complaint_id_is_stable_and_fits_in_bigint():
    a = complaint_id(11450001, "TOYOTA|RAV4|2021", "TIRES")
    assert a == complaint_id(11450001, "TOYOTA|RAV4|2021", "TIRES")
    assert a != complaint_id(11450001, "TOYOTA|RAV4|2021", "SUSPENSION")
    assert a != complaint_id(11450001, "LEXUS|NX|2021", "TIRES")
    assert 0 <= a < 2**63
    assert complaint_id(1, "TOYOTA|RAV4|2021", None) == complaint_id(
        1, "TOYOTA|RAV4|2021", ""
    )


def tiny_vehicles():
    """Same columns as vehicles_clean.csv (the parts the matching reads)."""
    return pl.DataFrame(
        {
            "vehicle_id": [1, 2, 3],
            "make": ["Toyota", "Audi", "Audi"],
            "model": ["RAV4 AWD", "A3", "A3 quattro"],
            "base_model": ["RAV4", "A3", "A3"],
            "year": [2021, 2022, 2022],
            "combined_mpg": [30.0, 32.0, 31.0],
            "city_mpg": [27.0, 29.0, 28.0],
            "highway_mpg": [34.0, 38.0, 37.0],
            "fuel_type": ["Regular Gasoline"] + ["Premium Gasoline"] * 2,
        }
    )


def test_match_name_uses_recall_rules_then_own_car_then_repeated_make():
    base, trims = _build_lookup(tiny_vehicles())
    known = {"TOYOTA|RAV4|2021", "AUDI|A3|2022", "TOYOTA|MIRAI|2021"}

    assert match_name("Toyota", "RAV4", 2021, base, trims, known) == (
        "TOYOTA|RAV4|2021",
        "base_model",
    )
    # A car the recall loader made for a name with no EPA match
    assert match_name("Toyota", "MIRAI", 2021, base, trims, known) == (
        "TOYOTA|MIRAI|2021",
        "nhtsa_name",
    )
    assert match_name("Audi", "AUDI A3", 2022, base, trims, known) == (
        "AUDI|A3|2022",
        "base_model_without_make",
    )
    # Never invents a car
    assert match_name("Toyota", "SUPRA", 2021, base, trims, known) == (None, None)
    # Only cars already in the database count
    assert match_name("Toyota", "RAV4", 2021, base, trims, set()) == (None, None)


def test_build_complaint_tables_routes_every_row():
    rows = []
    rows += complaint_rows(api_record(1, "SUSPENSION,TIRES"), "Toyota", "RAV4", 2021)
    rows += complaint_rows(api_record(2, "ENGINE", filed=""), "Toyota", "RAV4", 2021)
    supra = api_record(3, "ENGINE", cars=[("TOYOTA", "SUPRA", "2021")])
    rows += complaint_rows(supra, "Toyota", "SUPRA", 2021)
    # No product list, so the looked-up names are kept: two names, one car
    no_products = api_record(4, "AIR BAGS", cars=[])
    rows += complaint_rows(no_products, "Audi", "A3", 2022)
    rows += complaint_rows(no_products, "Audi", "AUDI A3", 2022)
    complaints = clean_complaints(rows)

    known = {"TOYOTA|RAV4|2021", "AUDI|A3|2022"}
    names = match_names(complaints, tiny_vehicles(), known)
    loaded, name_map, unmatched, no_date = build_complaint_tables(complaints, names)

    # ODI 1 has two components; ODI 4 came under two names for the same car
    assert sorted(loaded["odi_number"].to_list()) == [1, 1, 4]
    assert loaded["complaint_id"].n_unique() == loaded.height
    assert loaded["miles"].null_count() == loaded.height

    assert set(name_map["source"]) == {"NHTSA_COMPLAINTS"}
    assert set(name_map["source_model"]) == {"RAV4", "A3", "AUDI A3"}
    methods = dict(zip(name_map["source_model"], name_map["match_method"]))
    assert methods == {"RAV4": "exact", "A3": "exact", "AUDI A3": "cleaned_exact"}

    assert unmatched.select("model", "complaint_rows").rows() == [("SUPRA", 1)]
    assert no_date["odi_number"].to_list() == [2]


# --- end to end: complaints -> PostgreSQL -> dashboard query ----------------
TEST_DATABASE_URL = os.environ.get("TEST_DATABASE_URL")


@pytest.mark.skipif(not TEST_DATABASE_URL, reason="TEST_DATABASE_URL is not set")
def test_end_to_end_complaints_load():
    from src.load_complaints import load_complaints
    from src.load_postgres import connect, init_schema, load

    rows = []
    rows += complaint_rows(
        api_record(1, "SUSPENSION,TIRES", filed=dt.date.today().strftime("%m/%d/%Y"), crash=True),
        "Toyota",
        "RAV4",
        2021,
    )
    rows += complaint_rows(api_record(2, "ENGINE", filed=""), "Toyota", "RAV4", 2021)
    rows += complaint_rows(
        api_record(3, "ENGINE", cars=[("TOYOTA", "NOT A REAL CAR", "2021")]),
        "Toyota",
        "NOT A REAL CAR",
        2021,
    )
    complaints = clean_complaints(rows)
    vehicles_clean = pl.read_csv(PROCESSED_DIR / "vehicles_clean.csv")

    def scalar(conn, sql):
        return conn.execute(sql).fetchone()[0]

    with connect(TEST_DATABASE_URL) as conn:
        conn.execute((SQL_DIR / "00_reset.sql").read_text())
        init_schema(conn)
        load(conn)
        cars_before = scalar(conn, "SELECT count(*) FROM autoatlas.vehicles")
        recall_links = scalar(conn, "SELECT count(*) FROM autoatlas.recall_vehicles")

        # A dry run writes nothing.
        counts, _ = load_complaints(conn, complaints, vehicles_clean, dry_run=True)
        assert counts["complaint_rows"] == 2
        assert scalar(conn, "SELECT count(*) FROM autoatlas.complaints") == 0

        load_complaints(conn, complaints, vehicles_clean)
        load_complaints(conn, complaints, vehicles_clean)  # again: no duplicates

        assert scalar(conn, "SELECT count(*) FROM autoatlas.complaints") == 2
        assert scalar(conn, "SELECT count(*) FROM autoatlas.v_complaints_dedup") == 1
        # Nothing the main loader owns was changed.
        assert scalar(conn, "SELECT count(*) FROM autoatlas.vehicles") == cars_before
        assert scalar(conn, "SELECT count(*) FROM autoatlas.recall_vehicles") == recall_links

        reasons = conn.execute(
            "SELECT reason, count(*) FROM autoatlas.quarantine_rows "
            "WHERE source = 'NHTSA_COMPLAINTS' GROUP BY reason ORDER BY reason"
        ).fetchall()
        assert reasons == [("missing_received_date", 2), ("no_matching_vehicle", 2)]

        rate = conn.execute(
            "SELECT matched_names, unmatched_names FROM autoatlas.v_match_rate "
            "WHERE source = 'NHTSA_COMPLAINTS'"
        ).fetchone()
        assert rate == (1, 1)

        # The dashboard's comparison query now shows the complaint.
        result = conn.execute(
            "SELECT complaints_12m FROM autoatlas.compare_vehicles(ARRAY['TOYOTA|RAV4|2021'])"
        ).fetchone()
        assert result == (1,)

        # `make load` removes the complaint name-map rows; loading again restores them.
        load(conn)
        assert scalar(
            conn,
            "SELECT count(*) FROM autoatlas.vehicle_name_map WHERE source = 'NHTSA_COMPLAINTS'",
        ) == 0
        assert scalar(conn, "SELECT count(*) FROM autoatlas.complaints") == 2
        load_complaints(conn, complaints, vehicles_clean)
        assert scalar(
            conn,
            "SELECT count(*) FROM autoatlas.vehicle_name_map WHERE source = 'NHTSA_COMPLAINTS'",
        ) == 1
