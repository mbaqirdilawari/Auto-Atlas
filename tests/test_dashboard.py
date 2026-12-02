"""Tests for the dashboard (dashboard/).

The first group needs no database: formats, the "Not checked" rules, the
Recall outlook wording (natural frequencies, make notes) and the join of the
outlook track records. The last group runs dashboard/queries.py against the
test database and is skipped without TEST_DATABASE_URL. That database is
wiped first, so never point it at real data.
"""

import datetime as dt
import os
from pathlib import Path

import pandas as pd
import pytest

from dashboard import components as ui
from dashboard import queries

ROOT = Path(__file__).resolve().parents[1]
TEST_DATABASE_URL = os.environ.get("TEST_DATABASE_URL")


# --- formats ----------------------------------------------------------------
def test_money_rounds_to_whole_dollars_and_missing_is_never_zero():
    assert ui.money(1801.6) == "$1,802"
    assert ui.money(None) == "No estimate"
    assert ui.money(float("nan")) == "No estimate"
    assert ui.money(0) == "$0"


def test_money_range_collapses_when_both_ends_match():
    assert ui.money_range(1366, 1951) == "$1,366–$1,951"
    assert ui.money_range(1500.2, 1499.8) == "$1,500"
    assert ui.money_range(None, 1951) == "No estimate"


def test_dates_are_written_out():
    assert ui.fmt_date(dt.date(2026, 11, 23)) == "Nov 23, 2026"
    assert ui.fmt_date("2026-01-05") == "Jan 5, 2026"
    assert ui.fmt_date(None) == "date unknown"


def test_model_names_keep_their_codes():
    assert ui.display_model("PRIUS PRIME") == "Prius Prime"
    assert ui.display_model("CR-V") == "CR-V"
    assert ui.display_model("RAV4") == "RAV4"
    assert ui.display_model("ES 350") == "ES 350"
    assert ui.display_model("RS E-TRON GT") == "RS E-Tron GT"
    assert ui.car_name("TOYOTA", "RAV4", 2021) == "2021 Toyota RAV4"
    assert ui.car_name("BMW", "3 SERIES") == "BMW 3 Series"


def test_body_type_drops_the_drive_and_picks_an_icon():
    assert ui.body_type("Small Sport Utility Vehicle 4WD") == ("Small SUV", "directions_car")
    assert ui.body_type("Standard Pickup Trucks 2WD") == ("Standard pickup", "local_shipping")
    assert ui.body_type("Minivan - 2WD") == ("Minivan", "airport_shuttle")
    assert ui.body_type("Midsize Cars") == ("Midsize car", "directions_car")
    assert ui.body_type(None)[0] == "Body type not in EPA data"


# --- unknown is never 0 (data rule 2) ---------------------------------------
def test_recalls_not_checked_is_not_zero():
    assert ui.recalls_text(0, False) == "Not checked"
    assert ui.recalls_text(0, True) == "None found"
    assert ui.recalls_text(1, True) == "1 recall"
    assert ui.recalls_text(3, True) == "3 recalls"


def test_complaints_not_checked_is_not_zero():
    assert ui.complaints_text(0, False) == "Not checked"
    assert ui.complaints_text(None, True) == "Not checked"
    assert ui.complaints_text(0, True) == "0 reports"
    assert ui.complaints_text(1234, True) == "1,234 reports"


def test_complaints_checked_defaults_to_not_checked_for_unscored_cars():
    notes = pd.DataFrame({"vehicle_id": ["A", "B"], "complaints_checked": [True, False]})
    assert queries.complaints_checked(["A", "B", "C"], notes) == {"A": True, "B": False, "C": False}


def test_premium_fuel_never_claims_required_or_recommended():
    assert ui.fuel_text(["Regular Gasoline"]) == "Regular"
    assert ui.fuel_text(["Premium Gasoline"]) == "Premium fuel (EPA)"
    assert ui.fuel_text(["Premium Gasoline", "Regular Gasoline", "Regular Gasoline"]) == (
        "Premium fuel (EPA) on 1 of 3 trims")
    for text in (ui.fuel_text(["Premium Gasoline"]), ui.fuel_text(["Premium Gasoline", "Regular Gasoline"])):
        assert "required" not in text and "recommended" not in text


# --- 5-year headline ----------------------------------------------------------
def test_difference_sentence_in_plain_words():
    assert ui.difference_sentence(11_000, 8_900, "2021 Toyota RAV4") == (
        "$2,100 more over 5 years than the 2021 Toyota RAV4")
    assert ui.difference_sentence(8_000, 8_500, "RAV4") == "$500 less over 5 years than the RAV4"
    assert ui.difference_sentence(8_020, 8_000, "RAV4") == "About the same over 5 years as the RAV4"
    assert ui.difference_sentence(None, 8_000, "RAV4") == "No estimate to compare"


# --- Recall outlook wording ----------------------------------------------------
def test_natural_frequencies_round_the_share_times_ten():
    assert ui.in_ten(0.6047) == 6
    assert ui.in_ten(0.7727) == 8
    assert ui.in_ten(0.55) == 6  # halves round up, not to even
    assert ui.frequency_range(0.6047, 0.7727) == "about 6 to 8 in 10"
    assert ui.frequency_range(0.61, 0.64) == "about 6 in 10"


def test_tier_and_all_cars_sentences_match_the_plan():
    assert ui.tier_record_sentence(0.6047, 0.7727, "2021-2025") == (
        "In 2021–2025, about 6 to 8 in 10 model-years in this tier got a new recall within 12 months.")
    assert ui.all_cars_sentence(0.3234, 0.5429) == "All cars: about 3 to 5 in 10."
    assert ui.make_record_sentence("TOYOTA", 0.8129, 139) == (
        "Toyota model-years in this tier: about 8 in 10 (based on 139 quarterly checks).")
    assert "no track record" in ui.make_record_sentence("AUDI", None, 0)


def test_tier_labels_use_dots_and_neutral_words():
    assert ui.tier_label("High") == "●●● Higher"
    assert ui.tier_label("Medium") == "●●○ Middle"
    assert ui.tier_label("Low") == "●○○ Lower"
    assert ui.tier_label(None) == "Not checked"


def outlook_row(**overrides):
    row = {"risk_level": "Medium", "make": "TOYOTA", "tier_recalled_low": 0.3771, "tier_recalled_high": 0.6412,
           "backtest_years": "2021-2025", "make_tier_recalled": 0.5, "make_tier_rows": 300,
           "make_tier_status": "in_order", "make_tier_note": None}
    return row | overrides


def test_outlook_never_says_risk_or_shows_a_percentage():
    html = ui.outlook_cell(outlook_row()).lower()
    for word in ("risk", "safe", "%"):
        assert word not in html
    assert "safe" not in ui.OUTLOOK_FOOTER.lower().replace("safety rating", "")


def test_a_not_separated_make_leads_with_its_note_and_greys_the_dots():
    note = "In 2021–2025, the tiers did not separate Honda cars."
    html = ui.outlook_cell(outlook_row(make="HONDA", make_tier_status="not_separated", make_tier_note=note))
    assert html.index(note) < html.index("●●○")
    assert 'aa-dots aa-muted' in html


def test_a_partly_separated_make_shows_its_note_under_the_tier():
    note = "High and Medium Audi cars got recalls about equally often."
    html = ui.outlook_cell(outlook_row(make="AUDI", make_tier_status="partly_separated", make_tier_note=note))
    assert html.index("●●○") < html.index(note)
    assert "aa-muted" not in html


def test_a_car_without_a_tier_shows_not_checked():
    assert "Not checked" in ui.outlook_cell({})


def test_outlook_rows_join_the_database_tier_with_the_track_records():
    tiers = pd.DataFrame({"vehicle_id": ["TOYOTA|RAV4|2021", "HONDA|CR-V|2021"], "risk_level": ["Low", "Medium"]})
    vehicles = pd.DataFrame({"vehicle_id": ["TOYOTA|RAV4|2021", "HONDA|CR-V|2021"], "make": ["TOYOTA", "HONDA"]})
    by_make = pd.DataFrame({
        "make": ["TOYOTA", "TOYOTA", "HONDA"], "risk_level": ["Low", "Medium", "Medium"],
        "make_tier_recalled": [0.27, 0.6, 0.54], "make_tier_rows": [841, 400, 315]})
    record = pd.DataFrame({
        "risk_level": ["High", "Medium", "Low", "All cars"], "tier_recalled_low": [0.6, 0.38, 0.19, 0.32],
        "tier_recalled_high": [0.77, 0.64, 0.4, 0.54], "backtest_years": ["2021-2025"] * 4})
    notes = pd.DataFrame({"vehicle_id": ["HONDA|CR-V|2021"], "make_tier_status": ["not_separated"],
                          "make_tier_note": ["Honda note"]})
    out = queries.outlook_rows(tiers, by_make, record, notes, vehicles).set_index("vehicle_id")
    assert out.loc["TOYOTA|RAV4|2021", "make_tier_rows"] == 841  # the make's record for ITS tier
    assert out.loc["TOYOTA|RAV4|2021", "tier_recalled_low"] == 0.19
    assert out.loc["HONDA|CR-V|2021", "make_tier_note"] == "Honda note"
    assert pd.isna(out.loc["TOYOTA|RAV4|2021", "make_tier_note"])


def test_the_real_track_record_files_have_what_the_dashboard_reads():
    record = queries.read_tier_track_record.__wrapped__(queries.ML_DIR)
    assert {"High", "Medium", "Low", "All cars"} <= set(record.risk_level)
    by_make = queries.read_tier_track_record_by_make.__wrapped__(queries.ML_DIR)
    assert {"make", "risk_level", "make_tier_recalled", "make_tier_rows", "make_tier_note"} <= set(by_make.columns)
    notes = queries.read_score_notes.__wrapped__(queries.ML_DIR)
    assert notes.vehicle_id.is_unique
    # The files are one scoring run, and metrics.json names the same version.
    assert queries.files_scoring_run(queries.ML_DIR, queries.MODEL_DIR) is not None
    # The About page's findings can be computed from them.
    metrics = queries.read_model_metrics.__wrapped__(queries.MODEL_DIR)
    assert ui.outlook_findings(metrics, by_make)


def test_shortlist_colors_are_four_and_avoid_red_and_green():
    assert len(ui.SHORTLIST_COLORS) == ui.MAX_SHORTLIST == 4
    assert len(set(ui.SHORTLIST_COLORS)) == 4
    for hex_color in ui.SHORTLIST_COLORS:
        r, g, b = (int(hex_color[i:i + 2], 16) for i in (1, 3, 5))
        assert not (r > 180 and g < 90 and b < 90), f"{hex_color} reads as red"
        assert not (g > 140 and r < 90 and b < 120), f"{hex_color} reads as green"


# --- queries, against the test database --------------------------------------
@pytest.fixture(scope="module")
def sample_db():
    from src.load_postgres import connect, init_schema

    with connect(TEST_DATABASE_URL) as conn:
        conn.execute((ROOT / "sql" / "00_reset.sql").read_text())
        init_schema(conn)
        conn.execute((ROOT / "tests" / "sample_data.sql").read_text())
        yield conn


needs_db = pytest.mark.skipif(not TEST_DATABASE_URL, reason="TEST_DATABASE_URL is not set")


@needs_db
def test_regions_put_the_us_average_first(sample_db):
    regions = queries.load_regions(sample_db)
    assert regions.region_code.tolist() == ["NUS", "TST"]


@needs_db
def test_vehicles_list_every_car(sample_db):
    vehicles = queries.load_vehicles(sample_db)
    assert len(vehicles) == 6
    assert {"vehicle_id", "make", "model", "model_year", "vehicle_class"} <= set(vehicles.columns)


@needs_db
def test_comparison_keeps_the_shortlist_order_and_flags_unchecked_recalls(sample_db):
    cars = queries.load_comparison(sample_db, ("TESLA|MODEL 3|2019", "HONDA|CR-V|2019"), "NUS", 15000)
    assert cars.vehicle_id.tolist() == ["TESLA|MODEL 3|2019", "HONDA|CR-V|2019"]
    tesla, honda = cars.iloc[0], cars.iloc[1]
    assert not tesla.recalls_checked  # no NHTSA lookup: its 0 recalls mean "unknown"
    assert ui.recalls_text(tesla.recall_count, tesla.recalls_checked) == "Not checked"
    assert honda.recalls_checked and honda.recall_count == 2
    assert isinstance(honda.min_annual_fuel_cost, float)  # NUMERIC arrives as a number, not Decimal


@needs_db
def test_trims_follow_region_and_miles(sample_db):
    trims = queries.load_trims(sample_db, ("HONDA|CR-V|2019",), "NUS", 15000)
    assert len(trims) == 3
    awd = trims.set_index("epa_id").loc[40001]
    assert awd.annual_fuel_cost == pytest.approx(15000 / 29 * 3.0, abs=0.01)
    assert trims.set_index("epa_id").loc[40007].cost_note == "missing combined MPG in EPA data"
    cheaper = queries.load_trims(sample_db, ("HONDA|CR-V|2019",), "TST", 10000).set_index("epa_id")
    assert cheaper.loc[40001].annual_fuel_cost == pytest.approx(10000 / 29 * 2.9, abs=0.01)


@needs_db
def test_outlook_tiers_come_from_the_latest_scoring_run(sample_db):
    tiers = queries.load_outlook_tiers(sample_db, ("HONDA|CR-V|2019", "TOYOTA|RAV4|2019"))
    assert tiers.vehicle_id.tolist() == ["HONDA|CR-V|2019"]  # the RAV4 was never scored
    assert tiers.iloc[0].as_of_date == dt.date(2026, 11, 1)
    assert tiers.iloc[0].model_version == "v9"  # written last on that date
    assert tiers.iloc[0].risk_level in ui.TIERS


@needs_db
def test_data_dates_show_how_far_each_source_runs(sample_db):
    dates = queries.load_data_dates(sample_db, "NUS")
    assert dates == {
        "prices_to": dt.date(2026, 11, 16),
        "recalls_to": dt.date(2021, 5, 10),
        "complaints_to": dt.date(2026, 9, 1),
        "outlook_as_of": dt.date(2026, 11, 1),
    }


def test_an_unreachable_database_raises_database_unavailable():
    with pytest.raises(queries.DatabaseUnavailable):
        queries.connect("postgresql://nobody:wrong@127.0.0.1:1/none")


# --- Explore -------------------------------------------------------------------
def explore_cars():
    return pd.DataFrame({
        "vehicle_id": ["TOYOTA|RAV4|2021", "HONDA|CR-V|2021", "AUDI|A3|2021"],
        "make": ["TOYOTA", "HONDA", "AUDI"], "model": ["RAV4", "CR-V", "A3"], "model_year": [2021, 2021, 2021],
        "vehicle_class": ["Small Sport Utility Vehicle 4WD", "Small Sport Utility Vehicle 4WD", float("nan")],
        "best_combined_mpg": [40.0, 38.0, None], "min_annual_fuel_cost": [1366.0, 1438.0, None],
        "max_annual_fuel_cost": [1951.0, 1884.0, None], "recall_count": [1, 0, 0],
        "recalls_checked": [True, False, True], "complaints_12m": [76, 127, 0],
        "has_hybrid": [True, False, False], "has_premium": [False, False, False]})


def test_explore_rows_keep_unknowns_unknown_and_mark_make_notes():
    outlook = pd.DataFrame({"vehicle_id": ["TOYOTA|RAV4|2021", "HONDA|CR-V|2021"], "risk_level": ["Low", "Medium"],
                            "make_tier_note": [None, "Honda note"]})
    checked = {"TOYOTA|RAV4|2021": True, "HONDA|CR-V|2021": True}
    rows = ui.explore_rows(explore_cars(), outlook, checked, ["TOYOTA|RAV4|2021"])
    assert pd.isna(rows.loc["HONDA|CR-V|2021", ui.COL_RECALLS])  # not looked up: unknown, not 0
    assert pd.isna(rows.loc["AUDI|A3|2021", ui.COL_COMPLAINTS])  # never downloaded
    assert rows.loc["TOYOTA|RAV4|2021", ui.COL_RECALLS] == 1
    assert rows.loc["HONDA|CR-V|2021", ui.COL_OUTLOOK] == "●●○ Middle †"
    assert rows.loc["AUDI|A3|2021", ui.COL_OUTLOOK] == "Not checked"
    assert rows.loc["AUDI|A3|2021", ui.COL_BODY] == "Not in EPA data"
    assert rows.loc["TOYOTA|RAV4|2021", ui.COL_SHORTLISTED] == "✓"


def test_explore_filters():
    rows = ui.explore_rows(explore_cars(), pd.DataFrame(), {}, [])
    assert list(ui.filter_cars(rows).index) == list(rows.index)
    assert list(ui.filter_cars(rows, makes=["HONDA"]).index) == ["HONDA|CR-V|2021"]
    assert list(ui.filter_cars(rows, hybrid_only=True).index) == ["TOYOTA|RAV4|2021"]
    assert list(ui.filter_cars(rows, bodies=["Small SUV"]).index) == ["TOYOTA|RAV4|2021", "HONDA|CR-V|2021"]
    # "Regular only" leaves out the car with no EPA fuel data
    assert "AUDI|A3|2021" not in ui.filter_cars(rows, fuel=ui.FUEL_REGULAR).index
    assert ui.filter_cars(rows, fuel=ui.FUEL_PREMIUM).empty


def test_toggle_shortlist_adds_removes_and_stops_at_four():
    assert ui.toggle_shortlist(["A"], "B") == (["A", "B"], None)
    assert ui.toggle_shortlist(["A", "B"], "A") == (["B"], None)
    full, message = ui.toggle_shortlist(["A", "B", "C", "D"], "E")
    assert full == ["A", "B", "C", "D"] and "already has 4" in message


@needs_db
def test_explore_lists_every_car_with_its_filters(sample_db):
    cars = queries.load_explore(sample_db, "NUS", 15000).set_index("vehicle_id")
    assert len(cars) == 6
    assert cars.loc["TOYOTA|RAV4|2019", "has_hybrid"] and cars.loc["TOYOTA|RAV4|2019", "has_premium"]
    assert not cars.loc["HONDA|CR-V|2019", "has_hybrid"]
    assert not cars.loc["FORD|F-250|2019", "has_premium"]  # no EPA data: flags are False, not missing


# --- Car profile: complaints ----------------------------------------------------
def complaint_rows():
    return pd.DataFrame({
        "received_date": [dt.date(2026, 11, 2), dt.date(2026, 10, 5), dt.date(2026, 10, 20),
                          dt.date(2026, 3, 1), dt.date(2025, 1, 1)],
        "components": ["AIR BAGS:SENSOR; AIR BAGS", "ENGINE", "ENGINE; ELECTRICAL SYSTEM", "ENGINE", "BRAKES"],
    })


def test_part_name_keeps_the_top_level_part():
    assert ui.part_name("AIR BAGS:SENSOR:OCCUPANT CLASSIFICATION") == "Air bags"
    assert ui.part_name(" ENGINE ") == "Engine"


def test_complaint_months_fill_quiet_months_with_zero():
    months = ui.complaint_months(complaint_rows(), dt.date(2026, 11, 24), months=3)
    assert months.reports.tolist() == [0, 2, 1]  # Sep, Oct, Nov 2026
    assert ui.complaint_months(complaint_rows().iloc[:0], dt.date(2026, 11, 24), months=2).reports.sum() == 0


def test_top_parts_count_each_complaint_once_per_part():
    parts = ui.top_parts(complaint_rows(), dt.date(2026, 11, 24)).set_index("part")
    assert parts.at["Engine", "reports"] == 3  # Oct, Oct, Mar; the 2025 brake report is too old
    assert parts.at["Air bags", "reports"] == 1  # named twice in one complaint, counted once
    assert parts.at["Engine", "share"] == pytest.approx(3 / 4)
    assert "Brakes" not in parts.index


def test_complaint_trend_in_plain_words():
    recent, before, sentence = ui.complaint_trend(complaint_rows(), dt.date(2026, 11, 24))
    assert (recent, before) == (3, 1)
    assert sentence.startswith("About as many reports")  # a gap of 2 or less is noise
    rising = pd.DataFrame({"received_date": [dt.date(2026, 10, 1)] * 12 + [dt.date(2026, 3, 1)] * 4,
                           "components": ["X"] * 16})
    assert ui.complaint_trend(rising, dt.date(2026, 11, 24))[2] == (
        "More reports in the last 6 months (12) than in the 6 months before (4).")
    many = pd.DataFrame({"received_date": [dt.date(2026, 10, 1)] * 10 + [dt.date(2026, 3, 1)] * 10,
                         "components": ["X"] * 20})
    assert ui.complaint_trend(many, dt.date(2026, 11, 24))[2].startswith("About as many reports")


# --- Fuel costs -----------------------------------------------------------------
def test_fuel_cost_and_a_price_rise():
    assert ui.fuel_cost(15000, 30, 3.0) == pytest.approx(1500)
    assert ui.extra_cost_for_rise(15000, 30) == pytest.approx(250)  # $0.50 more a gallon
    assert ui.fuel_cost(15000, None, 3.0) is None
    assert ui.fuel_cost(15000, 30, None) is None


def test_run_status_always_has_a_word_and_an_icon():
    for status in ("success", "running", "failed", None, "something new"):
        word, icon, color = ui.run_status(status)
        assert word and icon.startswith(":material/")
    assert ui.run_status("failed")[2] == "red"


@needs_db
def test_recall_history_is_one_row_per_campaign_newest_first(sample_db):
    history = queries.load_recall_history(sample_db, "HONDA|CR-V|2019")
    assert history.campaign_number.tolist() == ["20V100000", "19V500000"]
    assert history.iloc[0].components == "BACK OVER PREVENTION; ELECTRICAL SYSTEM"


@needs_db
def test_complaints_are_deduplicated_per_owner_report(sample_db):
    complaints = queries.load_complaints(sample_db, "HONDA|CR-V|2019")
    assert len(complaints) == 3  # ODI 11000001 has two component rows
    summary = queries.load_complaint_summary(sample_db, "HONDA|CR-V|2019")
    assert summary["complaints_total"] == 3
    assert summary["complaints_data_as_of"] == dt.date(2026, 9, 1)


@needs_db
def test_gas_prices_for_the_region_and_the_us_average(sample_db):
    history = queries.load_gas_price_history(sample_db, "TST")
    assert set(history.region_code) == {"TST", "NUS"}
    latest = queries.load_latest_prices(sample_db, "NUS")
    assert latest["EPMR"] == (3.0, dt.date(2026, 11, 16))
    assert latest["EPMP"][0] == 3.9
    assert "EPMP" not in queries.load_latest_prices(sample_db, "TST")


@needs_db
def test_coverage_counts(sample_db):
    cover = queries.load_coverage(sample_db)
    assert cover["vehicles"] == 6
    assert cover["recalls_checked"] == 3
    assert (cover["nhtsa_vehicles"], cover["nhtsa_with_epa"]) == (3, 2)
    assert queries.load_pipeline_runs(sample_db).empty


def test_reasons_split_and_blank_means_none():
    assert ui.split_reasons("3 recalls in the last 12 months; Last recalled 2 months ago") == [
        "3 recalls in the last 12 months", "Last recalled 2 months ago"]
    assert ui.split_reasons("") == []
    # Missing = not saved for this scoring run: nothing can be said, not "nothing pushed it up"
    assert ui.split_reasons(None) is None
    assert ui.split_reasons(float("nan")) is None


def test_score_notes_tell_no_reasons_from_reasons_never_saved(tmp_path):
    base = "vehicle_id,complaints_checked,make_tier_status,make_tier_note"
    (tmp_path / "recall_risk_scores.csv").write_text(f"{base},top_reasons\nA,true,in_order,,\nB,true,in_order,,x; y\n")
    notes = queries.read_score_notes.__wrapped__(tmp_path).set_index("vehicle_id")
    assert notes.at["A", "top_reasons"] == "" and notes.at["B", "top_reasons"] == "x; y"
    old = tmp_path / "old"
    old.mkdir()
    (old / "recall_risk_scores.csv").write_text(f"{base}\nA,true,in_order,\n")
    assert queries.read_score_notes.__wrapped__(old).top_reasons.isna().all()


# --- Explore sorting: unknowns always last ---------------------------------------
def sortable_rows():
    cars = pd.concat([explore_cars(), pd.DataFrame({
        "vehicle_id": ["TOYOTA|PRIUS|2021"], "make": ["TOYOTA"], "model": ["PRIUS"], "model_year": [2021],
        "vehicle_class": ["Midsize Cars"], "best_combined_mpg": [56.0], "min_annual_fuel_cost": [976.0],
        "max_annual_fuel_cost": [1004.0], "recall_count": [0], "recalls_checked": [True],
        "complaints_12m": [5], "has_hybrid": [True], "has_premium": [False]})], ignore_index=True)
    outlook = pd.DataFrame({"vehicle_id": ["TOYOTA|RAV4|2021", "HONDA|CR-V|2021", "TOYOTA|PRIUS|2021"],
                            "risk_level": ["Low", "Medium", "High"], "make_tier_note": [None, "Honda note", None]})
    checked = {"TOYOTA|RAV4|2021": True, "HONDA|CR-V|2021": True, "TOYOTA|PRIUS|2021": True}
    return ui.explore_rows(cars, outlook, checked, [])


@pytest.mark.parametrize("column, unknown", [
    (ui.COL_COST_LOW, "AUDI|A3|2021"),      # no EPA data: no estimate
    (ui.COL_COST_HIGH, "AUDI|A3|2021"),
    (ui.COL_MPG, "AUDI|A3|2021"),
    (ui.COL_RECALLS, "HONDA|CR-V|2021"),    # recalls not checked
    (ui.COL_COMPLAINTS, "AUDI|A3|2021"),    # complaints not downloaded
    (ui.COL_OUTLOOK, "AUDI|A3|2021"),       # no tier
])
@pytest.mark.parametrize("descending", [False, True])
def test_unknowns_sort_last_in_both_directions(column, unknown, descending):
    order = list(ui.sort_cars(sortable_rows(), column, descending).index)
    assert order[-1] == unknown


def test_the_cheapest_car_comes_first_not_the_one_without_an_estimate():
    order = list(ui.sort_cars(sortable_rows(), ui.COL_COST_LOW).index)
    assert order[0] == "TOYOTA|PRIUS|2021"
    order = list(ui.sort_cars(sortable_rows(), ui.COL_RECALLS).index)
    assert order[:2] == ["AUDI|A3|2021", "TOYOTA|PRIUS|2021"]  # checked zeros (A to Z); then 1; Not checked last
    assert order[-1] == "HONDA|CR-V|2021"


def test_outlook_sorts_by_tier_not_by_its_text():
    assert list(ui.sort_cars(sortable_rows(), ui.COL_OUTLOOK).index)[:3] == [
        "TOYOTA|RAV4|2021", "HONDA|CR-V|2021", "TOYOTA|PRIUS|2021"]  # Lower, Middle (with †), Higher
    assert list(ui.sort_cars(sortable_rows(), ui.COL_OUTLOOK, descending=True).index)[0] == "TOYOTA|PRIUS|2021"


def test_explore_display_writes_unknowns_as_words():
    shown = ui.explore_display(sortable_rows())
    assert list(shown.columns) == ui.BROWSE_COLUMNS
    assert (shown.at["AUDI|A3|2021", ui.COL_FUEL], shown.at["AUDI|A3|2021", ui.COL_MPG]) == ("No estimate", "No EPA data")
    assert shown.at["HONDA|CR-V|2021", ui.COL_RECALLS] == "Not checked"
    assert shown.at["TOYOTA|PRIUS|2021", ui.COL_FUEL] == "$976–$1,004"   # the range, as text


def test_browse_outlook_shows_ten_dots_and_the_word():
    by_make = pd.DataFrame({"make": ["TOYOTA", "HONDA"], "risk_level": ["Low", "Medium"],
                            "make_tier_recalled": [0.27, 0.54], "make_recalled": [0.4, 0.58],
                            "make_tier_status": ["in_order", "not_separated"]})
    outlook = pd.DataFrame({"vehicle_id": ["TOYOTA|RAV4|2021", "HONDA|CR-V|2021"], "risk_level": ["Low", "Medium"],
                            "make_tier_note": [None, "Honda note"]})
    rows = ui.explore_rows(explore_cars(), outlook, {}, [], by_make=by_make)
    assert rows.at["TOYOTA|RAV4|2021", ui.COL_OUTLOOK] == "●●●○○○○○○○ Lower"
    assert rows.at["HONDA|CR-V|2021", ui.COL_OUTLOOK] == "●●●●●●○○○○ Middle †"   # Honda: the make's overall record
    assert list(ui.sort_cars(rows, ui.COL_OUTLOOK).index)[:2] == ["TOYOTA|RAV4|2021", "HONDA|CR-V|2021"]


def test_browse_search_matches_make_and_model():
    rows = ui.explore_rows(explore_cars(), pd.DataFrame(), {}, [])
    assert list(ui.filter_cars(rows, text="toyota").index) == ["TOYOTA|RAV4|2021"]
    assert list(ui.filter_cars(rows, text="honda cr").index) == ["HONDA|CR-V|2021"]
    assert ui.filter_cars(rows, text="tesla").empty


# --- shell (docs/dashboard_design.md, "Shell") ------------------------------------
def test_miles_from_a_link_are_clamped():
    assert ui.clamp_miles("12000") == 12000
    assert ui.clamp_miles("90000") == ui.MAX_MILES == 40000  # above the slider: clamped
    assert ui.clamp_miles(None) == ui.DEFAULT_MILES
    assert ui.clamp_miles("lots") == ui.DEFAULT_MILES
    assert ui.clamp_miles("-5") == ui.DEFAULT_MILES


def test_gas_change_from_a_link_snaps_to_the_slider():
    assert ui.parse_gas("0.5") == 0.5
    assert ui.parse_gas("0.6") == 0.5
    assert ui.parse_gas("5") == 2.0
    assert ui.parse_gas("-3") == -1.0
    assert ui.parse_gas(None) == 0.0
    assert ui.parse_gas("nan") == 0.0


def test_driving_label():
    assert ui.driving_label("U.S. average", 15000) == "U.S. average · 15,000 mi a year"
    assert ui.region_label("NUS", {"NUS": "U.S."}) == "U.S. average"
    assert ui.region_label("SCA", {"SCA": "California"}) == "California"


# --- Compare (docs/dashboard_design.md, build step 2) ------------------------------------
from decimal import Decimal  # noqa: E402


def trim_rows(*rows):
    """(epa_id, mpg, price, priced) -> rows shaped like fuel_cost_by_variant."""
    return pd.DataFrame([{"epa_id": e, "combined_efficiency": m, "price_usd_per_gal": p,
                          "annual_fuel_cost": 1.0 if priced else None} for e, m, p, priced in rows])


def test_gas_change_math_per_trim():
    assert ui.trim_yearly_cost(15000, 30, 3.0) == Decimal("1500.00")
    assert ui.trim_yearly_cost(15000, 30, 3.0, 0.5) == Decimal("1750.00")   # miles / MPG x (price + change)
    assert ui.trim_yearly_cost(15000, 30, 3.0, -1.0) == Decimal("1000.00")
    assert ui.trim_yearly_cost(15000, None, 3.0) is None


def test_division_is_rounded_the_way_postgresql_does():
    # 12,345 / 18 x 3.642 is exactly 2,497.805, but PostgreSQL rounds the
    # division to 16 decimals first (685.8333333333333333), giving 2,497.80.
    assert ui.pg_div(Decimal(12345), Decimal("18.0")) == Decimal("685.8333333333333333")
    assert ui.trim_yearly_cost(12345, 18.0, 3.642) == Decimal("2497.80")


def test_car_cost_is_the_average_of_priced_trims_rounded_to_dollars():
    trims = trim_rows((1, 30.0, 3.0, True), (2, 25.0, 3.0, True), (3, 20.0, 3.0, False))
    assert ui.car_yearly_cost(trims, 15000) == 1650.0           # (1500 + 1800) / 2; the unpriced trim is left out
    assert ui.car_yearly_cost(trims, 15000, trim_id=2) == 1800.0
    assert ui.car_yearly_cost(trims, 15000, 0.5) == 1925.0      # (1750 + 2100) / 2
    assert ui.car_yearly_cost(trim_rows((3, 20.0, 3.0, False)), 15000) is None


def test_cost_race_adds_up_year_by_year():
    race = ui.cost_race({"A": 1802.0, "B": None})
    assert list(race.car.unique()) == ["A"]                     # a car with no estimate isn't drawn
    assert race[race.car == "A"].total.tolist() == [0, 1802, 3604, 5406, 7208, 9010]


@pytest.mark.parametrize("totals, expected", [
    ({"2021 Toyota RAV4": 9010, "2021 BMW X3": 17285},
     "Over 5 years, the 2021 BMW X3 costs about $8,300 more to fuel than the 2021 Toyota RAV4."),
    ({"A": 9010, "B": 8570, "C": 17290},
     "Over 5 years, the C costs about $8,700 more to fuel than the B. The A falls in between."),
    ({"A": 9010, "B": 8570, "C": 17290, "D": 12000},
     "Over 5 years, the C costs about $8,700 more to fuel than the B. The A and the D fall in between."),
    ({"A": 9010, "B": 9060},
     "Over 5 years, these cars cost about the same to fuel (within $100)."),
    ({"A": 9010, "B": 17290, "C": None},
     "Over 5 years, the B costs about $8,300 more to fuel than the A. "
     "The C has no EPA fuel data, so it isn't included."),
    ({"A": None, "B": None},
     "None of these cars has EPA fuel data, so there's no cost estimate."),
    ({"A": 9014, "B": None},
     "Over 5 years, the A costs about $9,010 to fuel. The B has no EPA fuel data, so it isn't included."),
])
def test_fuel_answer_sentences(totals, expected):
    assert ui.fuel_answer(totals) == expected


def test_fuel_answer_never_names_a_winner():
    text = ui.fuel_answer({"A": 9000, "B": 12000, "C": 15000}).lower()
    for word in ("best", "winner", "recommend", "cheaper"):
        assert word not in text


def test_end_labels_are_spaced_but_keep_their_order():
    values = [9010, 8570, 17290, 8600]
    pos = ui.spread_labels(values, min_gap=300)
    ordered = sorted(pos)
    assert all(b - a >= 300 - 1e-9 for a, b in zip(ordered, ordered[1:]))
    assert sorted(range(4), key=lambda i: pos[i]) == sorted(range(4), key=lambda i: values[i])
    assert pos[2] == 17290                                       # far from the others: not moved
    assert ui.spread_labels([100, 5000], 300) == [100, 5000]


@pytest.mark.parametrize("share, filled", [(0.2747, 3), (0.5818, 6), (0.05, 1), (0.0, 0), (1.0, 10), (None, 0)])
def test_ten_dots_fill_in_ten(share, filled):
    html = ui.ten_dots_html(share)
    assert html.count("background:") == filled
    assert html.count("border:1.5px") == 10 - filled
    assert f'aria-label="{filled} out of 10"' in html


def test_ten_dots_go_grey_for_makes_the_tiers_dont_separate():
    assert ui.INK not in ui.ten_dots_html(0.6, muted=True)
    assert ui.outlook_share("Low", 0.27, 0.58, "not_separated") == 0.58
    assert ui.outlook_share("Low", 0.27, 0.58, "in_order") == 0.27


def test_outlook_sentence():
    assert ui.outlook_sentence("TOYOTA", "Low", 0.2747, "in_order", "2021-2025") == (
        "About 3 in 10 Toyota model-years with a Lower outlook got a new recall within 12 months (2021–2025).")
    assert "whatever their outlook" in ui.outlook_sentence("HONDA", "Medium", 0.58, "not_separated", "2021-2025")


def test_only_differences_hides_rows_that_are_all_the_same():
    rows = {"Fuel type": ["Regular", "Regular"], "Trims": ["7", "3"], "Hybrid": ["Some trims", "Some trims"]}
    kept, hidden = ui.differing_rows(rows)
    assert list(kept) == ["Trims"] and hidden == 2
    assert ui.hidden_rows_line(2) == "2 rows hidden because they are the same for every car."
    assert ui.hidden_rows_line(0) == ""


def test_recall_sentence_uses_counts_only():
    assert ui.recall_answer([("2021 BMW X3", 10, True), ("2021 Toyota RAV4", 1, True),
                             ("2021 Honda CR-V", 0, False)]) == (
        "The 2021 BMW X3 has had 10 recalls and the 2021 Toyota RAV4 has had 1 recall. "
        "The 2021 Honda CR-V hasn't been checked yet.")
    assert ui.recall_answer([("A", 0, True)]) == "No recalls were found for the A."
    assert ui.recall_answer([("A", 0, False), ("B", 0, False)]) == "The A and the B haven't been checked yet."


def test_short_names_add_the_year_only_when_needed():
    cars = [("TOYOTA|RAV4|2021", "TOYOTA", "RAV4", 2021), ("TOYOTA|RAV4|2023", "TOYOTA", "RAV4", 2023),
            ("BMW|X3|2021", "BMW", "X3", 2021)]
    assert ui.short_names(cars) == {"TOYOTA|RAV4|2021": "RAV4 2021", "TOYOTA|RAV4|2023": "RAV4 2023",
                                    "BMW|X3|2021": "X3"}


def test_popular_comparisons_skip_missing_cars():
    assert ("TOYOTA|RAV4|2021", "HONDA|CR-V|2021") in ui.POPULAR_COMPARISONS
    assert ui.popular_comparisons({"TOYOTA|RAV4|2021", "HONDA|CR-V|2021"}) == [("TOYOTA|RAV4|2021", "HONDA|CR-V|2021")]


def test_trend_word():
    rising = pd.DataFrame({"received_date": [dt.date(2026, 10, 1)] * 12 + [dt.date(2026, 3, 1)] * 4})
    assert ui.trend_word(rising, dt.date(2026, 11, 24)) == "Rising"
    assert ui.trend_word(rising.iloc[:0], dt.date(2026, 11, 24)) == "Steady"


@needs_db
def test_cost_race_at_no_gas_change_equals_the_database_for_every_car(sample_db):
    ids = tuple(queries.load_vehicles(sample_db).vehicle_id)
    for miles in (15000, 12345):
        cars = queries.load_comparison(sample_db, ids, "NUS", miles).set_index("vehicle_id")
        trims = queries.load_trims(sample_db, ids, "NUS", miles)
        for vid in ids:
            t = trims[trims.vehicle_id == vid]
            yearly = ui.car_yearly_cost(t, miles)
            db = cars.at[vid, "avg_annual_fuel_cost"]
            if yearly is None:
                assert pd.isna(db)
                continue
            race = ui.cost_race({vid: yearly})
            assert race[race.year == 5].total.iloc[0] == 5 * db
            for r in t.dropna(subset=["annual_fuel_cost"]).itertuples():
                assert ui.car_yearly_cost(t, miles, trim_id=r.epa_id) == r.annual_fuel_cost


# --- Home (docs/dashboard_design.md, build step 3) -------------------------------------
def test_home_eyebrow_is_computed_from_the_car_list():
    cars = pd.DataFrame({"make": ["TOYOTA", "TOYOTA", "HONDA"], "model_year": [2020, 2025, 2023]})
    assert ui.home_eyebrow(cars) == "3 cars · 2 makes · 2020–2025 models"
    assert ui.home_eyebrow(cars.iloc[:1]) == "1 car · 1 make · 2020 models"


# --- Visual identity (docs/dashboard_design.md) -------------------------------------------
def test_note_texts_match_the_spec_and_never_turn_unknown_into_zero():
    assert ui.fuel_note(1802.0) == "$1,802 a year"
    assert ui.fuel_note(None) == "no EPA fuel data"
    assert ui.recalls_note(1, True, "Air bags", dt.date(2023, 12, 20)) == "1 · air bags, 2023"
    assert ui.recalls_note(0, True) == "none found"
    assert ui.recalls_note(0, False) == "not checked yet"
    assert ui.outlook_note(0.2747) == "about 3 in 10"
    assert ui.outlook_note(0.58, "not_separated") == "about 6 in 10, whatever the tier"
    assert ui.outlook_note(None) == "not scored yet"
    # A tier without its track record (files from another scoring run) still says the tier
    assert ui.outlook_note(None, None, "Low") == "lower outlook"
    assert ui.complaints_note("Steering", True) == "steering"
    assert ui.complaints_note(None, False) == "not checked yet"


def test_annotated_car_survives_the_html_sanitizer_and_reads_as_text():
    notes = [("Fuel", "$1,802 a year"), ("Recall outlook", "about 3 in 10"), ("Recalls", "1 · air bags, 2023")]
    html = ui.annotated_car_html(notes, title="The 2021 Toyota RAV4")
    assert "<svg" not in html                                # st.html strips <svg>; the lines are an image
    assert html.count('class="aa-note-in aa-note"') == 3     # the notes are real HTML text
    assert "$1,802 a year" in html and "1 · air bags, 2023" in html
    assert 'aria-label="The 2021 Toyota RAV4"' in html
    import base64 as b64
    svg = b64.b64decode(html.split("base64,")[1].split('"')[0]).decode()   # the full drawing, with the note marks
    assert "prefers-reduced-motion: reduce" in svg and "stroke-dashoffset" in svg
    assert ui.MINT in svg                                    # the note dots
    still = ui.annotated_car_html(notes, title="t", animate=False)
    assert "class='d'" not in b64.b64decode(still.split("base64,")[1].split('"')[0]).decode()


def test_band_css_has_no_raw_svg_for_the_sanitizer_to_drop():
    assert "<svg" not in ui.identity_css()
    assert "st-key-band_" in ui.identity_css()


def test_controls_show_formatted_numbers():
    assert ui.miles_label(15000) == "15,000 mi a year"
    assert ui.gas_label(0.5) == "+$0.50 a gallon"
    assert ui.gas_label(-0.25) == "−$0.25 a gallon"
    assert ui.gas_label(0) == "No change"
    assert ui.clamp_miles("12345") == 12000                  # snaps to the slider's 1,000-mile steps
    assert set(ui.MILES_OPTIONS) >= {0, 15000, 40000} and 0.5 in ui.GAS_OPTIONS


def test_dots_text():
    assert ui.dots_text(0.2747) == "●●●○○○○○○○"
    assert ui.dots_text(None) == "○" * 10


# --- About the data: recall coverage, computed from the loaded data ----------------------
def test_recall_coverage_sentence():
    cov = {"cars": 560, "cars_checked": 246, "cars_with_recalls": 180, "campaigns": 562,
           "first_report": dt.date(2019, 7, 1), "last_report": dt.date(2026, 10, 16)}
    assert ui.recall_coverage_sentence(cov) == (
        "NHTSA recalls were looked up for 246 of 560 cars: 562 campaigns, reported Jul 1, 2019 to "
        "Oct 16, 2026, 180 cars with at least one. The other 314 show recalls as Not checked, not zero.")
    assert "Not checked" not in ui.recall_coverage_sentence(cov | {"cars_checked": 560})
    assert ui.recall_coverage_sentence(cov | {"campaigns": 0}).startswith("No NHTSA recalls are loaded yet")


@needs_db
def test_recall_coverage_comes_from_the_tables(sample_db):
    cov = queries.load_recall_coverage(sample_db)
    assert (cov["cars"], cov["cars_checked"], cov["campaigns"], cov["cars_with_recalls"]) == (6, 3, 3, 3)
    assert (cov["first_report"], cov["last_report"]) == (dt.date(2019, 7, 1), dt.date(2021, 5, 10))


def test_an_unreachable_database_is_reported_not_cached():
    assert queries.database_reachable("postgresql://nobody:wrong@127.0.0.1:1/none") is False


@needs_db
def test_a_reachable_database_is_reported(sample_db):
    assert queries.database_reachable(TEST_DATABASE_URL) is True


def test_export_numbers_round_like_the_screen():
    for value in (14435.0, 18115.0, 9010.0, 2887.5, 1801.49):
        assert ui.money(value) == f"${ui.whole_dollars(value):,}"
        assert ui.money_10(value) == f"${ui.nearest_10(value):,}"
    assert ui.nearest_10(14435.0) == 14440      # the RAV4 Hybrid in California, 20,000 mi, +$0.50


# --- Recall campaign size (recalls.vehicles_affected) -------------------------------------
@pytest.mark.parametrize("value, vehicles", [
    (1_234_567, "about 1.2 million vehicles"),
    (2_000_000, "about 2 million vehicles"),
    (300_000, "about 300,000 vehicles"),
    (45_210, "about 45,000 vehicles"),
    (1_234, "about 1,200 vehicles"),
    (456, "about 460 vehicles"),
    (37, "37 vehicles"),
    (1, "1 vehicle"),
    (None, ""),                 # empty: show nothing, never 0
    (float("nan"), ""),
    (0, ""),
])
def test_campaign_vehicles(value, vehicles):
    assert ui.campaign_vehicles(value) == vehicles


def test_campaign_size_says_it_covers_the_whole_campaign():
    assert ui.campaign_size_text(1_234_567) == "Campaign covers about 1.2 million vehicles across all models"
    assert ui.campaign_size_tooltip(1_234_567) == "Campaign size: about 1.2 million vehicles (all models)"
    assert ui.campaign_size_text(37) == "Campaign covers 37 vehicles across all models"
    for empty in (None, float("nan"), 0):
        assert ui.campaign_size_text(empty) == "" and ui.campaign_size_tooltip(empty) == ""


def test_campaign_line_shows_the_size_only_when_known():
    assert ui.campaign_line("23V865000", 1_200_000) == (
        "23V865000 · Campaign size: about 1.2 million vehicles (all models)")
    assert ui.campaign_line("23V865000", None) == "23V865000"
    assert ui.campaign_line("23V865000", 0) == "23V865000"


def _timeline_campaigns(history):
    chart = ui.recall_timeline_chart([{"name": "Car", "color": "#000000", "checked": True, "history": history}],
                                     dt.date(2026, 10, 16)).to_dict()
    rows = [r for d in chart["datasets"].values() for r in d if "campaign" in r]
    return sorted(r["campaign"] for r in rows)


def test_timeline_tooltip_works_with_and_without_campaign_sizes():
    history = pd.DataFrame({"campaign_number": ["20V100000", "21V200000"],
                            "report_date": [dt.date(2020, 2, 15), dt.date(2021, 5, 10)],
                            "components": ["SEAT BELTS", "AIR BAGS"], "influenced_by": ["MFR", "MFR"],
                            "summary": ["s", "s"], "remedy": ["r", "r"],
                            "campaign_units_affected": [1_234_567, None]})
    assert _timeline_campaigns(history) == [
        "20V100000 · Campaign size: about 1.2 million vehicles (all models)", "21V200000"]
    # Before the loader switch the column is empty for every campaign; older data may not have it at all.
    assert _timeline_campaigns(history.assign(campaign_units_affected=None)) == ["20V100000", "21V200000"]
    assert _timeline_campaigns(history.drop(columns="campaign_units_affected")) == ["20V100000", "21V200000"]


@needs_db
def test_recall_history_carries_the_campaign_size(sample_db):
    history = queries.load_recall_history(sample_db, "HONDA|CR-V|2019").set_index("campaign_number")
    assert history.at["19V500000", "campaign_units_affected"] == 120000
    assert ui.campaign_size_text(history.at["20V100000", "campaign_units_affected"]) == (
        "Campaign covers about 45,000 vehicles across all models")


# --- one scoring run: the files must match the database's latest scores -------------
RUN_V2 = {"model_version": "v2-logistic_C1-data20261112", "as_of_date": "2026-11-12"}
RUN_V21 = {"model_version": "v2.1-logistic_C1-data20261112", "as_of_date": "2026-11-12"}


def write_scores(folder, version, as_of="2026-11-12", metrics_version=None):
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "recall_risk_scores.csv").write_text(
        "vehicle_id,as_of_date,model_version,complaints_checked,make_tier_status,make_tier_note,top_reasons\n"
        f"A,{as_of},{version},true,in_order,,x\nB,{as_of},{version},false,in_order,,\n")
    if metrics_version:
        (folder / "metrics.json").write_text(f'{{"model_version": "{metrics_version}"}}')
    return folder


def test_the_files_scoring_run_is_read_from_the_scores_file(tmp_path):
    files = write_scores(tmp_path / "ml", RUN_V21["model_version"])
    assert queries.files_scoring_run(files, tmp_path / "none") == RUN_V21
    # metrics.json from another run makes the files inconsistent
    other = write_scores(tmp_path / "ml2", RUN_V21["model_version"], metrics_version=RUN_V2["model_version"])
    assert queries.files_scoring_run(other, other) is None
    assert queries.files_scoring_run(tmp_path / "missing", tmp_path) is None


def test_files_and_database_must_be_the_same_scoring_run():
    assert queries.same_scoring_run(RUN_V21, dict(RUN_V21))
    assert not queries.same_scoring_run(RUN_V2, RUN_V21)  # same date, other version
    assert not queries.same_scoring_run(RUN_V21, {**RUN_V21, "as_of_date": "2026-11-19"})
    assert not queries.same_scoring_run(None, RUN_V21)
    assert not queries.same_scoring_run(RUN_V21, None)


def test_files_from_another_run_are_treated_as_missing(tmp_path, monkeypatch):
    files = write_scores(tmp_path / "ml", RUN_V2["model_version"])
    monkeypatch.setattr(queries, "latest_scoring_run", lambda: RUN_V21)
    with pytest.raises(queries.ScoringRunMismatch):
        queries.check_scoring_run(files, tmp_path)
    # every page catches FileNotFoundError and leaves the files out
    assert issubclass(queries.ScoringRunMismatch, FileNotFoundError)
    monkeypatch.setattr(queries, "latest_scoring_run", lambda: RUN_V2)
    queries.check_scoring_run(files, tmp_path)  # same run: no error


def test_without_the_files_reasons_say_they_are_unavailable():
    assert ui.reasons_markdown(None) == "Reasons aren't available for this scoring run."
    assert ui.reasons_markdown([]).startswith("Nothing pushed")
    assert "- 3 recalls" in ui.reasons_markdown(["3 recalls"])
    # The "covers more cars" caption only while some recalls are Not checked
    assert ui.reasons_caption("the Recalls tab", recalls_not_checked=False) is None
    assert "Not checked" in ui.reasons_caption("the Recalls tab", recalls_not_checked=True)


def test_without_the_files_only_cars_with_complaints_count_as_checked():
    empty = pd.DataFrame(columns=["vehicle_id", "complaints_checked"])
    assert queries.complaints_checked(["A", "B"], empty, frozenset({"A"})) == {"A": True, "B": False}
    assert queries.complaints_checked(["A"], None, frozenset()) == {"A": False}


def tiny_metrics(in_order=True, model_ap=0.70, rule_low=-0.03, rule_high=0.02):
    year = lambda y, m, r: {"year": y, "base_rate": 0.5, "average_score": 0.52,
                            "results": {"model": {"average_precision": m},
                                        "baseline_newest_recall_or_launch": {"average_precision": r}}}
    return {
        "splits": {"exam": ["2025-01-01", "2025-10-01"]},
        "exam_results": {"baseline_newest_recall_or_launch": {"average_precision": 0.6},
                         "baseline_recent_recalls": {"average_precision": 0.5}},
        "comparisons": {
            "final model vs baseline_newest_recall_or_launch": {
                "average_precision_diff_95ci": [rule_low, rule_high], "roc_auc_diff_95ci": [rule_low, rule_high]},
            "v2_timing_with_complaints vs v2_timing (do complaints help?)": {"roc_auc_diff": -0.03}},
        "backtest": [year(2024, model_ap, 0.6), year(2025, 0.55, 0.6)],
        "tier_summary": {"in_order_every_year": in_order,
                         "closest_call": {"tiers": "High vs Medium", "year": 2025, "gap": -0.0013}},
        "final_model": {"feature_set": "v2_timing"},
    }


def test_about_page_findings_are_computed_not_typed():
    by_make = pd.DataFrame({
        "make": ["AUDI", "AUDI", "TOYOTA"], "risk_level": ["High", "Medium", "High"],
        "make_tier_status": ["partly_separated", "partly_separated", "in_order"],
        "make_tier_note": ["High Audi cars got recalls less often than Medium ones.",
                           "High Audi cars got recalls less often than Medium ones.", None]})
    text = " ".join(ui.outlook_findings(tiny_metrics(in_order=False), by_make))
    assert "about as good as the best simple rule" in text
    assert "ahead of that year's best rule in 1 of 2 years" in text
    assert text.count("High Audi cars got recalls less often than Medium ones.") == 1  # once per make
    assert "Toyota" not in text
    assert "In 2025, Higher model-years got a recall less often than Middle ones (0.1 points apart)" in text
    assert "Complaints didn't improve it" in text
    # When the model clearly beats the rule, or the tiers are in order, it says so instead.
    text = " ".join(ui.outlook_findings(tiny_metrics(rule_low=0.01, rule_high=0.05), by_make.iloc[2:]))
    assert "better than the best simple rule" in text
    assert "weren't in order" not in text
    assert "in order for every make" in text


@pytest.mark.skipif(not TEST_DATABASE_URL, reason="TEST_DATABASE_URL is not set")
def test_latest_scoring_run_is_the_newest_date_then_the_version_written_last(sample_db):
    with sample_db.transaction(force_rollback=True):  # leave the sample data as it was
        _check_latest_run(sample_db)


def _check_latest_run(sample_db):
    sample_db.execute("DELETE FROM autoatlas.recall_risk_scores")
    sample_db.execute(
        "INSERT INTO autoatlas.recall_risk_scores (vehicle_id, as_of_date, risk_score, model_version, created_at) "
        "SELECT vehicle_id, DATE '2026-11-12', 0.5, v, c FROM autoatlas.vehicles, "
        "(VALUES ('v2-logistic_C1-data20261112', TIMESTAMPTZ '2026-11-30'), "
        "        ('v2.1-logistic_C1-data20261112', TIMESTAMPTZ '2026-12-01')) AS runs(v, c)")
    assert queries.load_latest_scoring_run(sample_db) == RUN_V21
    tiers = queries.load_outlook_tiers(sample_db, ["HONDA|CR-V|2019"])
    assert list(tiers.model_version) == [RUN_V21["model_version"]]  # one outlook, the newest run


# --- Home redesign -------------------------------------------------------------------
def test_popular_chips_are_short_with_full_names_in_the_tooltip():
    assert ui.short_chip("TOYOTA|RAV4|2021", "HONDA|CR-V|2021") == "RAV4 vs CR-V"
    assert ui.short_chip("TOYOTA|CAMRY|2022", "HONDA|ACCORD|2022") == "Camry vs Accord"
    assert ui.POPULAR_CHIPS == 3


def test_home_statement_is_built_from_the_numbers():
    cars = [("BMW|X3|2021", "BMW", "X3", 2021), ("TOYOTA|RAV4|2021", "TOYOTA", "RAV4", 2021)]
    bodies = {"BMW|X3|2021": "Small SUV", "TOYOTA|RAV4|2021": "Small SUV"}
    text = ui.home_statement(cars, {"BMW|X3|2021": 3457.0, "TOYOTA|RAV4|2021": 1802.0}, bodies)
    assert text == ("The 2021 BMW X3 and Toyota RAV4 are both small SUVs. Over 5 years, the X3 costs "
                    '<span class="aa-key">about $8,300 more to fuel.</span>')
    # Different years and bodies: both full names, no "both"
    cars2 = [("BMW|X3|2021", "BMW", "X3", 2021), ("TOYOTA|CAMRY|2022", "TOYOTA", "CAMRY", 2022)]
    text = ui.home_statement(cars2, {"BMW|X3|2021": 1800.0, "TOYOTA|CAMRY|2022": 1800.0},
                             {"BMW|X3|2021": "Small SUV", "TOYOTA|CAMRY|2022": "Midsize car"})
    assert text.startswith("The 2021 BMW X3 and the 2022 Toyota Camry.") and "about the same" in text
    # No EPA fuel data: no made-up gap
    text = ui.home_statement(cars, {"BMW|X3|2021": None, "TOYOTA|RAV4|2021": 1802.0}, bodies)
    assert "no EPA fuel data" in text and "$" not in text


def test_body_types_read_as_plurals():
    assert ui.body_plural("Small SUV") == "small SUVs"
    assert ui.body_plural("Minivan") == "minivans"


def test_note_cards_have_mono_uppercase_labels_and_respect_reduced_motion():
    html = ui.annotated_car_html([("Fuel", "$1,802 a year"), ("Recall outlook", "about 3 in 10")], title="t")
    assert html.count('class="aa-note-in aa-note"') == 2
    assert '<div class="aa-note-label">FUEL</div>' in html
    assert '<div class="aa-note-label">RECALL OUTLOOK</div>' in html
    assert "prefers-reduced-motion" in ui.identity_css() and "aa-note-in" in ui.identity_css()
    assert ui.MONO in ui.identity_css()  # the mono font is used for these labels only
    import base64
    svg = base64.b64decode(html.split('src="data:image/svg+xml;base64,')[1].split('"')[0]).decode()
    assert "prefers-reduced-motion: reduce" in svg and "clipPath" in svg  # contour shading clipped to the body


def test_home_race_draws_the_road_from_buy_to_year_5():
    ids = ["A", "B"]
    chart = ui.cost_race_chart(ids, {"A": 3457.0, "B": 1802.0}, {"A": "2021 BMW X3", "B": "2021 Toyota RAV4"},
                               {"A": "X3", "B": "RAV4"}, {"A": "#0072B2", "B": "#E69F00"}, {"A": 0, "B": 1},
                               height=190, road=True)
    spec = chart.to_dict()
    text = str(spec)
    assert "'Buy'" in text and "orient': 'top'" in text and "JetBrains Mono" in text
    assert ui.cost_race_chart(ids, {"A": None, "B": None}, {}, {}, {}, {}) is None


def test_trust_strip_shows_each_source_with_its_dates():
    dates = {"recalls_to": dt.date(2026, 11, 12), "complaints_to": dt.date(2026, 11, 24),
             "prices_to": dt.date(2026, 11, 23)}
    html = ui.trust_strip_html("2020–2025", 544, dates, 28, "region=NUS&miles=15000")
    for text in ["EPA fuel economy", "model years 2020–2025", "544 recall campaigns, reported to Nov 12, 2026",
                 "Owner complaints to Nov 24, 2026", "28 regions", "week of Nov 23, 2026",
                 'href="browse?region=NUS&amp;miles=15000" target="_self">Browse cars →',
                 'href="about?region=NUS&amp;miles=15000" target="_self">About the data →',
                 'href="fuel_costs?region=NUS&amp;miles=15000" target="_self">Fuel costs →']:
        assert text in html, text
    assert html.count('class="aa-trust-cell"') == 3
    assert "Not a safety rating" not in html  # the footer says it


def test_gas_sparkline_uses_the_regions_regular_price_for_the_last_year():
    weeks = pd.date_range("2025-01-06", periods=100, freq="W-MON")
    history = pd.DataFrame({"week_date": list(weeks) * 2, "region_code": ["R10"] * 100 + ["NUS"] * 100,
                            "product_code": "EPMR", "price_usd_per_gal": [3.0 + i / 100 for i in range(100)] * 2})
    chart, price, week = ui.gas_sparkline(history, "R10")
    assert price == pytest.approx(3.99) and week == weeks[-1]
    assert ui.gas_sparkline(history, "SCA") is None



# --- Compare redesign --------------------------------------------------------------
def test_answer_sentences_accent_their_key_part():
    html = ui.accent_html(ui.fuel_answer({"2021 Toyota RAV4": 9010, "2021 BMW X3": 17290}), "fuel")
    assert '<span class="aa-key">about $8,300 more to fuel</span>' in html
    html = ui.accent_html("The 2021 BMW X3 has had 10 recalls and the 2021 Toyota RAV4 has had 1 recall.", "recalls")
    assert html.count('class="aa-key"') == 2 and "2021" not in html.split("aa-key")[1][:6]
    html = ui.accent_html("The A & B has a Middle Recall outlook.", "outlook")
    assert "A &amp; B" in html and '<span class="aa-key">Middle</span>' in html


def test_complaints_answer_in_shortlist_order_and_names_unchecked_cars():
    text = ui.complaints_answer([("2021 BMW X3", 51, True), ("2021 Toyota RAV4", 67, True),
                                 ("2021 Audi A3", None, False), ("2021 Honda CR-V", 0, True)])
    assert text == ("In the last 12 months, owners sent NHTSA 51 reports about the 2021 BMW X3, "
                    "67 reports about the 2021 Toyota RAV4 and no reports about the 2021 Honda CR-V. "
                    "Complaints for the 2021 Audi A3 weren't downloaded.")
    for word in ("best", "worst", "winner", "most", "fewest"):
        assert word not in text.lower()


def test_outlook_answer_states_each_tier_and_who_has_none():
    text = ui.outlook_answer([("2021 BMW X3", "Medium", "in_order", "BMW"),
                              ("2021 Honda CR-V", "Medium", "not_separated", "Honda"),
                              ("2021 Toyota RAV4", "Low", "in_order", "Toyota"),
                              ("2021 Audi A3", None, None, "Audi")])
    assert text == ("The 2021 BMW X3 has a Middle Recall outlook, the 2021 Honda CR-V a Middle one "
                    "(the tiers don't separate Honda cars) and the 2021 Toyota RAV4 a Lower one. "
                    "The 2021 Audi A3 has no Recall outlook yet.")
    for word in ("best", "worst", "winner", "risk"):
        assert word not in text.lower()


def test_trend_is_short_with_the_definition_kept_for_the_popover():
    assert ui.trend_text("Falling") == "Falling over the last 6 months"
    assert "6 months before" in ui.TREND_DEFINITION


def test_scoreboard_rows_never_show_unknowns_as_zero():
    html = ui.scoreboard_rows_html(17290.0, 3458.0, (2608.0, 4401.0), 5, False, 10, True, "Medium", 0.53, "in_order")
    for text in ['<div class="aa-mono">Fuel, 5 years</div>', "$17,290", "$2,608–$4,401 a year across 5 trims",
                 '<div class="aa-mono">Recalls</div>', ">10<", '<div class="aa-mono">Recall outlook</div>', "Middle"]:
        assert text in html, text
    unknown = ui.scoreboard_rows_html(None, None, None, 0, False, 0, False, None, None, None)
    assert "No estimate" in unknown and unknown.count("Not checked") == 2 and ">0<" not in unknown
    muted = ui.scoreboard_rows_html(8570.0, 1714.0, None, 3, True, 5, True, "Medium", 0.58, "not_separated")
    assert "Middle · Not separated" in muted and "$1,714 a year" in muted


def test_outlook_cards_keep_the_same_order_so_the_dots_line_up():
    by_make = pd.DataFrame({"make": ["HONDA", "BMW"], "risk_level": ["Medium", "Medium"],
                            "make_tier_recalled": [0.52, 0.45], "make_recalled": [0.58, 0.45],
                            "make_tier_status": ["not_separated", "partly_separated"],
                            "make_tier_note": ["Honda note", "BMW note"]})
    for make in ("HONDA", "BMW"):
        html = ui.outlook_card_html(make, "Medium", by_make, "2021-2025")
        assert html.index("aa-dots10") < html.index("Middle outlook") < html.index("model-years") \
            < html.index("aa-make-note")



def test_outlook_card_can_leave_the_make_note_for_after_the_why_button():
    by_make = pd.DataFrame({"make": ["HONDA"], "risk_level": ["Medium"], "make_tier_recalled": [0.52],
                            "make_recalled": [0.58], "make_tier_status": ["not_separated"],
                            "make_tier_note": ["Honda note"]})
    assert "Honda note" not in ui.outlook_card_html("HONDA", "Medium", by_make, "2021-2025", with_note=False)
    assert ui.outlook_make_note("HONDA", "Medium", by_make) == "Honda note"
    assert ui.outlook_make_note("BMW", "Medium", by_make) is None
    assert "aa-make-note" in ui.make_note_html("Honda note") and ui.make_note_html(None) == ""


def test_the_car_name_is_the_profile_link():
    import re

    link = ui.profile_link("TOYOTA|RAV4|2021", "2021 Toyota RAV4",
                           {"region": "NUS", "miles": 15000, "car": ["BMW|X3|2021"]})
    assert link.startswith("car?region=NUS&miles=15000&car=BMW%7CX3%7C2021&profile=TOYOTA%7CRAV4%7C2021")
    # LinkColumn shows what the display_text regex captures: the car's name
    assert re.search(ui.PROFILE_LINK_TEXT, link).group(1) == "2021 Toyota RAV4"



def test_about_page_sentences_say_all_when_it_is_true():
    assert ui.recalls_checked_caption(559, 559) == "Every car's recalls were checked."
    assert ui.recalls_checked_caption(560, 246) == "314 cars show recalls as Not checked."
    assert ui.outlook_coverage_sentence(559, 559, []) == "All 559 cars have a Recall outlook."
    assert ui.outlook_coverage_sentence(560, 559, ["2021 Audi A3"]) == (
        "560 cars (559 with a Recall outlook). Not scored: the 2021 Audi A3.")
    assert ui.outlook_coverage_sentence(560, 550, ["x"] * 10).endswith("Not scored: 10 cars.")
