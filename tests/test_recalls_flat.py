"""Tests for the NHTSA bulk recall file (no network).

The rows below are made up but laid out like FLAT_RCL_POST_2010.txt:
tab-separated, no header, fields in the order of NHTSA's RCL.txt.
"""

import datetime as dt
import zipfile

import polars as pl
import pytest

from src.ingest_nhtsa_recalls_flat import (
    FIELDS,
    compare_with_known,
    read_flat_zip,
    scope_from_vehicles,
    select_our_recalls,
    validate,
)

SUMMARY = "The passenger occupant detection system may malfunction and switch off the air bag."


def flat_row(
    campno="21V043000",
    make="LEXUS",
    model="RX350",
    year="2021",
    component="AIR BAGS",
    rcltype="V",
    potaff="1234",
    influenced="MFR",
    rcdate="20210203",
    summary=SUMMARY,
):
    values = {name: "" for name in FIELDS}
    values.update(
        RECORD_ID="1",
        CAMPNO=campno,
        MAKETXT=make,
        MODELTXT=model,
        YEARTXT=year,
        MFGCAMPNO="20TA01",
        COMPNAME=component,
        MFGNAME="Toyota Motor Engineering & Manufacturing",
        RCLTYPECD=rcltype,
        POTAFF=potaff,
        INFLUENCED_BY=influenced,
        MFGTXT="TOYOTA",
        RCDATE=rcdate,
        DESC_DEFECT=summary,
        CONEQUENCE_DEFECT='A "disabled" air bag increases the risk of injury.',
        CORRECTIVE_ACTION="Dealers will update the software, free of charge.",
    )
    return "\t".join(values[name] for name in FIELDS)


def write_zip(tmp_path, lines):
    path = tmp_path / "FLAT_RCL_POST_2010.zip"
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("FLAT_RCL_POST_2010.txt", "\n".join(lines) + "\n")
    return path


MAKES = {"LEXUS": "Lexus", "MERCEDES-BENZ": "Mercedes-Benz"}


def test_scope_comes_from_the_epa_vehicles():
    vehicles = pl.DataFrame({"make": ["Lexus", "Mercedes-Benz", "Lexus"], "year": [2020, 2025, 2022]})
    assert scope_from_vehicles(vehicles) == (MAKES, 2020, 2025)


def test_reads_a_headerless_file_with_quotes_and_extra_trailing_fields(tmp_path):
    extra = flat_row() + "\tNEW FIELD\tANOTHER"  # NHTSA may add fields at the end
    flat = read_flat_zip(write_zip(tmp_path, [extra, flat_row(campno="22V100000")]))

    assert flat.columns == FIELDS
    assert flat.height == 2
    assert flat["CAMPNO"].to_list() == ["21V043000", "22V100000"]
    assert flat["CONEQUENCE_DEFECT"][0].startswith('A "disabled"')


def test_a_header_line_is_dropped(tmp_path):
    header = "\t".join(FIELDS)
    flat = read_flat_zip(write_zip(tmp_path, [header, flat_row()]))
    assert flat["CAMPNO"].to_list() == ["21V043000"]


def test_empty_fields_become_null(tmp_path):
    flat = read_flat_zip(write_zip(tmp_path, [flat_row(potaff="  ", influenced="")]))
    assert flat["POTAFF"][0] is None
    assert flat["INFLUENCED_BY"][0] is None


def test_keeps_only_our_vehicle_recalls(tmp_path):
    lines = [
        flat_row(),                                   # kept
        flat_row(component="ELECTRICAL SYSTEM"),      # kept: second component
        flat_row(),                                   # repeat of the first row
        flat_row(make="FORD", model="F-150"),         # not one of our makes
        flat_row(year="2019"),                        # before our model years
        flat_row(year="9999"),                        # unknown model year
        flat_row(rcltype="E", campno="21E010000"),    # equipment, not a vehicle
        flat_row(make="MERCEDES-BENZ", model="GLC300", year="2023",
                 campno="23V629000", rcdate="20230911", potaff="", influenced="ODI"),
    ]
    flat = read_flat_zip(write_zip(tmp_path, lines))
    out = select_our_recalls(flat, MAKES, 2020, 2025)

    assert out.height == 3
    assert out.select("make", "model", "year").unique().sort("make").rows() == [
        ("Lexus", "RX350", 2021),
        ("Mercedes-Benz", "GLC300", 2023),
    ]
    lexus = out.filter(pl.col("component") == "AIR BAGS").row(0, named=True)
    assert lexus["report_date"] == dt.date(2021, 2, 3)
    assert lexus["vehicles_affected"] == 1234
    assert lexus["influenced_by"] == "MFR"

    glc = out.filter(pl.col("make") == "Mercedes-Benz").row(0, named=True)
    assert glc["vehicles_affected"] is None  # blank size stays unknown, not 0
    assert glc["influenced_by"] == "ODI"


def test_validate_accepts_good_rows(tmp_path):
    flat = read_flat_zip(write_zip(tmp_path, [flat_row()]))
    validate(select_our_recalls(flat, MAKES, 2020, 2025))


def test_validate_accepts_campaign_numbers_with_letters(tmp_path):
    flat = read_flat_zip(write_zip(tmp_path, [flat_row(campno="21V00J000", rcdate="20211227")]))
    validate(select_our_recalls(flat, MAKES, 2020, 2025))


def test_validate_rejects_shifted_columns(tmp_path):
    flat = read_flat_zip(write_zip(tmp_path, [flat_row(campno="LEXUS")]))
    with pytest.raises(ValueError, match="campaign numbers"):
        validate(select_our_recalls(flat, MAKES, 2020, 2025))


def test_validate_rejects_dates_from_the_wrong_year(tmp_path):
    flat = read_flat_zip(write_zip(tmp_path, [flat_row(rcdate="20150101")]))
    with pytest.raises(ValueError, match="disagree"):
        validate(select_our_recalls(flat, MAKES, 2020, 2025))


def test_validate_rejects_missing_dates(tmp_path):
    flat = read_flat_zip(write_zip(tmp_path, [flat_row(rcdate="")]))
    with pytest.raises(ValueError, match="report date"):
        validate(select_our_recalls(flat, MAKES, 2020, 2025))


def test_validate_rejects_descriptions_that_are_not_text(tmp_path):
    flat = read_flat_zip(write_zip(tmp_path, [flat_row(summary="Y")]))
    with pytest.raises(ValueError, match="DESC_DEFECT"):
        validate(select_our_recalls(flat, MAKES, 2020, 2025))


def test_compare_with_known_finds_missing_campaigns_and_date_mismatches():
    bulk = pl.DataFrame(
        {
            "campaign_number": ["21V043000", "21V043000", "22V100000"],
            "report_date": [dt.date(2021, 2, 3), dt.date(2021, 2, 3), dt.date(2022, 5, 1)],
        }
    )
    known = pl.DataFrame(
        {
            "campaign_number": ["21V043000", "22V100000", "23V999000"],
            "make": ["Lexus", "Lexus", "Audi"],
            "model": ["RX350", "NX", "A3"],
            "year": [2021, 2022, 2023],
            "report_date": [dt.date(2021, 2, 3), dt.date(2022, 6, 1), dt.date(2023, 1, 1)],
        }
    )
    summary, missing = compare_with_known(bulk, known)

    assert summary == {
        "known_campaigns": 3,
        "found_in_bulk_file": 2,
        "date_mismatches": 1,
        "largest_date_gap_days": 31,
        "bulk_file_campaigns": 2,
    }
    assert missing["campaign_number"].to_list() == ["23V999000"]
