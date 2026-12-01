"""Tests for the Recall Radar data and feature steps (no files, no network).

The most important ones are the no-leakage tests: features may only use
events BEFORE the cutoff, and the label only events ON OR AFTER it.
"""

import datetime as dt

import polars as pl
import pytest

from src.ml.data import (
    clean_nhtsa_model,
    complaint_events,
    link_names,
    part_group,
    plug_in_or_electric_word,
    recall_events,
)
from src.ml.features import (
    AGE_CAP_MONTHS,
    COMPLAINT_FEATURES,
    FEATURE_SETS,
    MODEL_RECALL_CAP_MONTHS,
    RECALL_FEATURES,
    TIMING_FEATURES,
    add_labels,
    add_months,
    build_features,
    build_grid,
    last_labeled_cutoff,
    quarter_starts,
    scoring_grid,
)

D = dt.date
CAR = "HONDA|CR-V|2023"


def cars_table():
    return pl.DataFrame(
        {
            "car_id": [CAR, "TOYOTA|RAV4|2023"],
            "make": ["HONDA", "TOYOTA"],
            "model": ["CR-V", "RAV4"],
            "model_year": [2023, 2023],
            "body_type": ["suv", "suv"],
            "n_variants": [4, 6],
            "is_hybrid": [1, 1],
        },
        schema_overrides={"model_year": pl.Int32, "is_hybrid": pl.Int8},
    )


def recalls_table(rows):
    return pl.DataFrame(
        rows, schema={"car_id": pl.String, "campaign_number": pl.String, "report_date": pl.Date, "started_by": pl.String},
        orient="row",
    )


def complaints_table(rows):
    """rows: (car_id, odi, date, crash, fire, injuries, deaths, component)"""
    raw = pl.DataFrame(
        rows,
        schema={
            "car_id": pl.String, "odi_number": pl.Int64, "received_date": pl.Date,
            "crash": pl.Boolean, "fire": pl.Boolean, "injuries": pl.Int64,
            "deaths": pl.Int64, "component": pl.String,
        },
        orient="row",
    )
    per = raw.group_by("car_id", "odi_number").agg(
        pl.col("received_date").min(), pl.col("crash").any(), pl.col("fire").any(),
        pl.col("injuries").max(), pl.col("deaths").max(),
    )
    parts = raw.select("car_id", "odi_number", "component", "received_date").unique()
    return per, parts


def inputs_for(recalls, complaints, data_end=D(2026, 11, 12)):
    per, parts = complaints
    return {
        "cars": cars_table(),
        "recalls": recalls,
        "complaints": per,
        "components": parts,
        "data_end": data_end,
    }


def one_row(inputs, cutoff, car=CAR):
    grid = pl.DataFrame({"car_id": [car], "cutoff": [cutoff]})
    return build_features(grid, inputs).row(0, named=True)


# ---------------------------------------------------------------------------
# Dates and rows
# ---------------------------------------------------------------------------
def test_add_months_handles_month_ends_and_years():
    assert add_months(D(2023, 1, 31), 1) == D(2023, 2, 28)
    assert add_months(D(2023, 11, 1), 3) == D(2024, 2, 1)
    assert add_months(D(2024, 4, 1), -12) == D(2023, 4, 1)


def test_quarter_starts_are_jan_apr_jul_oct():
    assert quarter_starts(D(2022, 5, 15), D(2023, 1, 1)) == [
        D(2022, 7, 1), D(2022, 10, 1), D(2023, 1, 1)
    ]


def test_last_labeled_cutoff_leaves_a_full_year_of_answers():
    assert last_labeled_cutoff(D(2026, 11, 12)) == D(2025, 10, 1)
    assert last_labeled_cutoff(D(2026, 10, 1)) == D(2025, 10, 1)
    assert last_labeled_cutoff(D(2026, 9, 30)) == D(2025, 7, 1)


def test_rows_start_when_the_model_year_goes_on_sale():
    grid = build_grid(cars_table().head(1), D(2023, 1, 1))
    assert grid["cutoff"].to_list() == [D(2022, 7, 1), D(2022, 10, 1), D(2023, 1, 1)]


def test_scoring_grid_keeps_only_cars_already_on_sale():
    # Model year 2028 goes on sale on July 1, 2027, after the scoring date.
    cars = cars_table().with_columns(pl.Series("model_year", [2023, 2028], dtype=pl.Int32))
    assert scoring_grid(cars, D(2026, 11, 12))["car_id"].to_list() == [CAR]


# ---------------------------------------------------------------------------
# No leakage
# ---------------------------------------------------------------------------
CUTOFF = D(2024, 4, 1)


def base_events():
    recalls = recalls_table([
        (CAR, "23V100000", D(2023, 6, 1), "MFR"),
        (CAR, "24V050000", D(2024, 3, 31), "MFR"),   # day before the cutoff: a feature
        (CAR, "24V200000", D(2024, 4, 1), "NHTSA"),  # on the cutoff: label only
    ])
    complaints = complaints_table([
        (CAR, 1, D(2023, 5, 1), False, False, 0, 0, "STEERING"),
        (CAR, 2, D(2024, 3, 31), True, False, 1, 0, "STEERING"),
        (CAR, 3, D(2024, 4, 1), True, True, 2, 1, "ENGINE"),  # on the cutoff: ignored
    ])
    return recalls, complaints


def test_features_use_only_events_before_the_cutoff():
    recalls, complaints = base_events()
    row = one_row(inputs_for(recalls, complaints), CUTOFF)

    assert row["recalls_total"] == 2
    assert row["recalls_12m"] == 2
    assert row["complaints_total"] == 2
    assert row["complaints_3m"] == 1
    assert row["crash_12m"] == 1
    assert row["fire_12m"] == 0
    assert row["deaths_12m"] == 0
    assert row["top_component_12m"] == "STEERING"


def test_adding_future_events_changes_no_feature():
    recalls, complaints = base_events()
    before = one_row(inputs_for(recalls, complaints), CUTOFF)

    later_recalls = pl.concat([recalls, recalls_table([
        (CAR, "25V001000", D(2025, 1, 1), "MFR"),
        ("HONDA|CR-V|2024", "24V300000", D(2024, 6, 1), "MFR"),  # same model, other year, later
    ])])
    per, parts = complaints
    more = complaints_table([(CAR, 9, D(2024, 6, 1), True, True, 5, 2, "AIR BAGS")])
    later = (pl.concat([per, more[0]], how="vertical_relaxed"), pl.concat([parts, more[1]]))
    after = one_row(inputs_for(later_recalls, later), CUTOFF)

    features = sorted(
        set(FEATURE_SETS["v1_with_complaints"]["inputs"]) | set(TIMING_FEATURES) | {"complaints_3m", "complaints_12m"}
    )
    assert {f: before[f] for f in features} == {f: after[f] for f in features}


def test_label_window_is_cutoff_inclusive_and_end_exclusive():
    recalls = recalls_table([(CAR, "25V000000", D(2025, 4, 1), "MFR")])  # exactly 12 months later
    complaints = complaints_table([(CAR, 1, D(2023, 1, 1), False, False, 0, 0, "SEATS")])
    inputs = inputs_for(recalls, complaints)
    assert one_row(inputs, CUTOFF)["recall_next_12m"] == 0

    recalls = recalls_table([(CAR, "25V000000", D(2025, 3, 31), "MFR")])  # one day earlier
    assert one_row(inputs_for(recalls, complaints), CUTOFF)["recall_next_12m"] == 1


def test_label_is_unknown_until_the_year_ahead_is_over():
    recalls, complaints = base_events()
    inputs = inputs_for(recalls, complaints, data_end=D(2025, 3, 1))
    assert one_row(inputs, CUTOFF)["recall_next_12m"] is None


def test_labels_split_by_who_started_the_recall():
    recalls, complaints = base_events()
    row = one_row(inputs_for(recalls, complaints), CUTOFF)
    assert row["recall_next_12m"] == 1
    assert row["nhtsa_recall_next_12m"] == 1
    assert row["mfr_recall_next_12m"] == 0
    assert row["next_recall_campaign"] == "24V200000"


def test_labels_ignore_recalls_before_the_cutoff():
    recalls = recalls_table([(CAR, "24V050000", D(2024, 3, 31), "MFR")])
    grid = pl.DataFrame({"car_id": [CAR], "cutoff": [CUTOFF]})
    assert add_labels(grid, recalls, D(2026, 11, 12))["recall_next_12m"].to_list() == [0]


# ---------------------------------------------------------------------------
# Feature details
# ---------------------------------------------------------------------------
def test_months_without_a_recall_count_from_launch_when_never_recalled():
    recalls = recalls_table([])
    complaints = complaints_table([(CAR, 1, D(2023, 1, 1), False, False, 0, 0, "SEATS")])
    row = one_row(inputs_for(recalls, complaints), D(2023, 7, 1))
    assert row["ever_recalled"] == 0
    assert row["months_since_last_recall_or_launch"] == pytest.approx(12.0, abs=0.1)
    assert row["age_months"] == pytest.approx(12.0, abs=0.1)


def test_trend_and_top_part_share():
    rows = [(CAR, i, D(2024, 2, 1), False, False, 0, 0, "BRAKES") for i in range(3)]
    rows += [(CAR, 10, D(2023, 12, 1), False, False, 0, 0, "ENGINE")]
    row = one_row(inputs_for(recalls_table([]), complaints_table(rows)), CUTOFF)
    assert row["complaints_3m"] == 3
    assert row["complaints_prev_3m"] == 1
    assert row["complaint_trend"] > 0
    assert row["n_components_12m"] == 2
    assert row["top_component_share_12m"] == pytest.approx(0.75)


def test_complaint_volume_rank_compares_cars_on_the_same_date():
    rows = [(CAR, i, D(2024, 2, 1), False, False, 0, 0, "BRAKES") for i in range(5)]
    rows += [("TOYOTA|RAV4|2023", 99, D(2024, 2, 1), False, False, 0, 0, "BRAKES")]
    inputs = inputs_for(recalls_table([]), complaints_table(rows))
    grid = pl.DataFrame({"car_id": [CAR, "TOYOTA|RAV4|2023"], "cutoff": [CUTOFF, CUTOFF]})
    table = build_features(grid, inputs).sort("car_id")
    assert table["complaints_12m_rank"].to_list() == [1.0, 0.0]


def test_feature_lists_exist_in_the_table():
    recalls, complaints = base_events()
    row = one_row(inputs_for(recalls, complaints), CUTOFF)
    for name in RECALL_FEATURES + COMPLAINT_FEATURES + TIMING_FEATURES:
        assert row[name] is not None, name


def test_same_model_recalls_count_other_model_years_before_the_cutoff():
    recalls = recalls_table([
        ("HONDA|CR-V|2024", "24V010000", D(2024, 2, 1), "MFR"),    # other year, 2 months before
        ("HONDA|CR-V|2021", "22V020000", D(2022, 1, 1), "MFR"),    # other year, over 12 months before
        ("HONDA|CR-V|2024", "24V500000", D(2024, 4, 1), "MFR"),    # on the cutoff: not known yet
        ("HONDA|CR-V HYBRID|2024", "24V030000", D(2024, 3, 1), "MFR"),  # a different model
        ("TOYOTA|RAV4|2023", "24V040000", D(2024, 3, 1), "MFR"),   # a different make
    ])
    complaints = complaints_table([(CAR, 1, D(2023, 1, 1), False, False, 0, 0, "SEATS")])
    row = one_row(inputs_for(recalls, complaints), CUTOFF)
    assert row["model_recalls_12m"] == 1
    assert row["model_months_since_last_recall"] == pytest.approx(2.0, abs=0.1)
    assert row["recalls_total"] == 0  # the car's own history is unchanged


def test_a_model_never_recalled_gets_the_capped_value():
    complaints = complaints_table([(CAR, 1, D(2023, 1, 1), False, False, 0, 0, "SEATS")])
    row = one_row(inputs_for(recalls_table([]), complaints), CUTOFF)
    assert row["model_recalls_12m"] == 0
    assert row["model_months_since_last_recall"] == MODEL_RECALL_CAP_MONTHS


def test_age_is_capped_and_months_use_a_log_scale():
    import math

    complaints = complaints_table([(CAR, 1, D(2023, 1, 1), False, False, 0, 0, "SEATS")])
    young = one_row(inputs_for(recalls_table([]), complaints), D(2023, 7, 1))   # 12 months on sale
    old = one_row(inputs_for(recalls_table([]), complaints), D(2029, 7, 1))     # 84 months on sale
    assert young["log_age_capped"] == pytest.approx(math.log(13), abs=0.01)
    assert old["log_age_capped"] == pytest.approx(math.log(AGE_CAP_MONTHS + 1), abs=1e-4)
    assert young["log_months_since_recall_or_launch"] == pytest.approx(math.log(13), abs=0.01)


# ---------------------------------------------------------------------------
# Data helpers
# ---------------------------------------------------------------------------
def test_complaints_are_deduplicated_like_the_database_view():
    raw = pl.DataFrame(
        {
            "odi_number": [11, 11, 12],
            "make": ["Honda"] * 3,
            "model": ["CR-V"] * 3,
            "year": [2023] * 3,
            "component": ["ENGINE", "FUEL SYSTEM", "SEATS"],
            "received_date": [D(2024, 1, 2), D(2024, 1, 1), D(2024, 2, 1)],
            "crash": [False, True, False],
            "fire": [False, False, False],
            "injuries": [2, 2, 0],
            "deaths": [0, 0, 0],
        }
    )
    names = pl.DataFrame({"make": ["Honda"], "model": ["CR-V"], "year": [2023], "car_id": [CAR]})
    per, parts = complaint_events(raw, names)
    first = per.filter(pl.col("odi_number") == 11).row(0, named=True)
    assert per.height == 2
    assert first["received_date"] == D(2024, 1, 1)
    assert first["crash"] is True
    assert first["injuries"] == 2  # repeated on both rows, counted once
    assert parts.filter(pl.col("odi_number") == 11).height == 2


def test_recall_events_mark_who_started_the_recall():
    raw = pl.DataFrame(
        {
            "campaign_number": ["24V1", "24V1", "24V2"],
            "make": ["Honda"] * 3,
            "model": ["CR-V"] * 3,
            "year": [2023] * 3,
            "report_date": [D(2024, 1, 1)] * 3,
            "influenced_by": ["ODI", "ODI", "MFR"],
        }
    )
    names = pl.DataFrame({"make": ["Honda"], "model": ["CR-V"], "year": [2023], "car_id": [CAR]})
    events = recall_events(raw, names).sort("campaign_number")
    assert events["started_by"].to_list() == ["NHTSA", "MFR"]


def test_nhtsa_name_cleanup():
    aliases = {("TOYOTA", "SUPRA"): ("GR SUPRA",)}
    assert clean_nhtsa_model("Toyota", "redundant CAMRY", aliases) == ("CAMRY",)
    assert clean_nhtsa_model("Toyota", "SUPRA", aliases) == ("GR SUPRA",)
    assert clean_nhtsa_model("Honda", "CR-V", aliases) == ("CR-V",)


def test_an_alias_can_link_one_nhtsa_name_to_two_cars():
    # EPA lists the Metris as two cars; NHTSA's recalls just say "METRIS".
    vehicles_clean = pl.DataFrame(
        {
            "vehicle_id": [1, 2, 3],
            "make": ["Mercedes-Benz"] * 3,
            "model": ["Metris (Cargo Van)", "Metris (Passenger Van)", "GLE350"],
            "base_model": ["Metris Cargo", "Metris Passenger", "GLE-Class"],
            "year": [2021] * 3,
            "combined_mpg": [21.0, 21.0, 23.0],
            "city_mpg": [19.0, 19.0, 20.0],
            "highway_mpg": [24.0, 24.0, 26.0],
            "fuel_type": ["Premium Gasoline"] * 3,
        }
    )
    car_ids = {"MERCEDES-BENZ|METRIS CARGO|2021", "MERCEDES-BENZ|METRIS PASSENGER|2021",
               "MERCEDES-BENZ|GLE-CLASS|2021"}
    events = pl.DataFrame({"make": ["Mercedes-Benz", "Mercedes-Benz"], "model": ["METRIS", "AMG GLE63"],
                           "year": [2021, 2021]})
    aliases = {("MERCEDES-BENZ", "METRIS"): ("METRIS CARGO", "METRIS PASSENGER"),
               ("MERCEDES-BENZ", "AMG GLE63"): ("GLE-CLASS",)}
    linked = link_names(events, vehicles_clean, car_ids, aliases)
    assert sorted(linked.filter(pl.col("model") == "METRIS")["car_id"].to_list()) == [
        "MERCEDES-BENZ|METRIS CARGO|2021", "MERCEDES-BENZ|METRIS PASSENGER|2021"]
    assert linked.filter(pl.col("model") == "AMG GLE63")["car_id"].to_list() == ["MERCEDES-BENZ|GLE-CLASS|2021"]


# Plug-in and electric versions NHTSA files under a gasoline model's name.
NOT_LINKED_NAMES = [
    "RAV4 PRIME",
    "RAV4 PLUG-IN HYBRID",
    "PRIUS PRIME",
    "PRIUS PLUG-IN HYBRID",
    "NX PLUG-IN HYBRID",
    "RX PLUG-IN HYBRID",
    "TX PLUG-IN HYBRID",
    "CAYENNE E-HYBRID",
    "CAYENNE TURBO S E-HYBRID",
    "CAYENNE TURBO S HYB COUPE",
    "PANAMERA 4 E-HYBRID",
    "redundant CAYENNE E-HYBRID",
    "Q8 E-TRON",
    "Q8 SPORTBACK E-TRON",
    "RS E-TRON GT",
    "A7 E",
    "Q5 E PHEV",
    "AMG GT 63 S E COUPE",
    "MACAN ELECTRIC",
    "CR-V FUEL CELL EV",
    "530E IPERFORMANCE",
    "X5 XDRIVE45E",
]
# Gasoline (and ordinary hybrid) names that must keep linking.
LINKED_NAMES = [
    "E 350",
    "E 450 4MATIC",
    "E 450 4MATIC ALL-TERRAIN",
    "AMG E 53",
    "RAV4",
    "CAMRY HYBRID",
    "CAYENNE",
    "CAYENNE TURBO S",
    "Q8",
    "A7",
    "AMG GT 63 S",
    "MACAN",
]


@pytest.mark.parametrize("name", NOT_LINKED_NAMES)
def test_plug_in_and_electric_names_are_recognised(name):
    assert plug_in_or_electric_word(name) is not None


@pytest.mark.parametrize("name", LINKED_NAMES)
def test_gasoline_names_are_not_mistaken_for_plug_ins(name):
    assert plug_in_or_electric_word(name) is None


def plug_in_vehicles(rav4_trims):
    return pl.DataFrame(
        {
            "vehicle_id": list(range(1, len(rav4_trims) + 3)),
            "make": ["Toyota"] * len(rav4_trims) + ["Mercedes-Benz", "Audi"],
            "model": [*rav4_trims, "E450 4matic", "A7 quattro"],
            "base_model": ["RAV4"] * len(rav4_trims) + ["E-Class", "A7"],
            "year": [2021] * (len(rav4_trims) + 2),
            "combined_mpg": [30.0] * (len(rav4_trims) + 2),
            "city_mpg": [27.0] * (len(rav4_trims) + 2),
            "highway_mpg": [35.0] * (len(rav4_trims) + 2),
            "fuel_type": ["Regular Gasoline"] * (len(rav4_trims) + 2),
        }
    )


def test_plug_in_versions_are_not_linked_to_the_gasoline_car():
    """4 of the 2021 RAV4's 5 recalls were RAV4 Prime only."""
    vehicles_clean = plug_in_vehicles(["RAV4 AWD", "RAV4 Hybrid AWD"])
    car_ids = {"TOYOTA|RAV4|2021", "MERCEDES-BENZ|E-CLASS|2021", "AUDI|A7|2021"}
    names = [("Toyota", "RAV4 PRIME"), ("Toyota", "RAV4 PLUG-IN HYBRID"), ("Toyota", "RAV4"),
             ("Toyota", "RAV4 HYBRID"), ("Audi", "A7 E"), ("Audi", "A7"),
             ("Mercedes-Benz", "E 450 4MATIC"),
             ("Mercedes-Benz", "AMG GT 63 S E COUPE")]
    events = pl.DataFrame({"make": [m for m, _ in names], "model": [n for _, n in names],
                           "year": [2021] * len(names)})
    linked = dict(link_names(events, vehicles_clean, car_ids, {}).select("model", "car_id").iter_rows())

    assert linked["RAV4 PRIME"] is None
    assert linked["RAV4 PLUG-IN HYBRID"] is None
    assert linked["A7 E"] is None
    assert linked["AMG GT 63 S E COUPE"] is None
    assert linked["RAV4"] == linked["RAV4 HYBRID"] == "TOYOTA|RAV4|2021"
    assert linked["A7"] == "AUDI|A7|2021"
    assert linked["E 450 4MATIC"] == "MERCEDES-BENZ|E-CLASS|2021"  # E 350: real-data test


def test_a_plug_in_version_links_when_epa_lists_it_for_the_car():
    """The guard is about EPA's scope: if EPA had a RAV4 Prime trim, it would link."""
    vehicles_clean = plug_in_vehicles(["RAV4 AWD", "RAV4 Prime AWD"])
    events = pl.DataFrame({"make": ["Toyota"], "model": ["RAV4 PRIME"], "year": [2021]})
    linked = link_names(events, vehicles_clean, {"TOYOTA|RAV4|2021"}, {})
    assert linked["car_id"].to_list() == ["TOYOTA|RAV4|2021"]


def test_part_groups_line_up_complaints_and_recalls():
    assert part_group("AIR BAGS:SENSOR:FRONT") == "AIR BAGS"
    assert part_group("SERVICE BRAKES") == part_group("SERVICE BRAKES, HYDRAULIC:ABS") == "BRAKES"
    assert part_group("ENGINE") == part_group("ENGINE AND ENGINE COOLING:ENGINE") == "ENGINE"
    assert part_group(None) is None
