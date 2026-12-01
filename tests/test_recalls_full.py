"""Tests for the full-catalog recall download (no network).

The records below are shaped like results from
https://api.nhtsa.gov/recalls/recallsByVehicle.
"""

import datetime as dt

import polars as pl

from src.ingest_nhtsa_recalls_full import (
    clean_recalls,
    compare_with_existing,
    recall_model,
    recall_rows,
)


def api_recall(campaign, component="AIR BAGS", date="22/03/2021", make="LEXUS", model="ES", year="2021"):
    return {
        "Manufacturer": "Toyota Motor Engineering & Manufacturing",
        "NHTSACampaignNumber": campaign,
        "ReportReceivedDate": date,
        "Component": component,
        "Summary": "Toyota is recalling certain 2021 Lexus ES ...",
        "Consequence": "...",
        "Remedy": "...",
        "ModelYear": year,
        "Make": make,
        "Model": model,
    }


def test_recall_model_uses_the_name_the_api_returns():
    record = api_recall("21V100000", model="ES")
    assert recall_model(record, "Lexus", "ES 350", 2021) == "ES"


def test_recall_model_falls_back_to_the_looked_up_name():
    assert recall_model(api_recall("21V1", make="TOYOTA"), "Lexus", "ES", 2021) == "ES"
    assert recall_model(api_recall("21V1", year="2020"), "Lexus", "ES 350", 2021) == "ES 350"
    no_names = {"NHTSACampaignNumber": "21V1", "ReportReceivedDate": "22/03/2021"}
    assert recall_model(no_names, "Lexus", "ES 350", 2021) == "ES 350"


def test_recall_rows_skips_rows_without_a_campaign():
    assert recall_rows(api_recall(None), "Lexus", "ES", 2021) == []
    row = recall_rows(api_recall("21V100000"), "Lexus", "ES 350", 2021)[0]
    assert row["lookup_model"] == "ES 350"
    assert row["model"] == "ES"


def test_clean_recalls_parses_day_first_dates_and_drops_repeats():
    rows = []
    rows += recall_rows(api_recall("21V100000", date="22/03/2021"), "Lexus", "ES", 2021)
    # The same recall seen again through a second name
    rows += recall_rows(api_recall("21V100000", date="22/03/2021"), "Lexus", "ES 350", 2021)
    rows += recall_rows(api_recall("22V200000", date="2022-10-31T00:00:00"), "Lexus", "ES", 2021)
    rows += recall_rows(api_recall("23V300000", date="not a date"), "Lexus", "ES", 2021)

    df = clean_recalls(rows)

    assert df["campaign_number"].to_list() == ["21V100000", "22V200000", "23V300000"]
    dates = dict(zip(df["campaign_number"], df["report_date"]))
    assert dates["21V100000"] == dt.date(2021, 3, 22)  # day first
    assert dates["22V200000"] == dt.date(2022, 10, 31)  # ISO also accepted
    assert dates["23V300000"] is None


def test_compare_with_existing_counts_campaigns_per_make(tmp_path):
    existing = tmp_path / "recalls_clean.csv"
    pl.DataFrame(
        {"campaign_number": ["A", "B"], "make": ["Lexus", "Toyota"]}
    ).write_csv(existing)
    full = clean_recalls(
        recall_rows(api_recall("A"), "Lexus", "ES", 2021)
        + recall_rows(api_recall("C"), "Lexus", "ES", 2021)
    )

    table = compare_with_existing(full, existing)

    assert table.rows() == [("Lexus", 2, 1), ("Toyota", 0, 1)]
