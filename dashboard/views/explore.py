"""Browse cars: every car in one table (docs/dashboard_design.md, "Browse cars").

A search box and filters (make, year, body type; hybrid and fuel under "More
filters") above the table; the Sort control sorts with unknowns always last.
Ticking a row adds that car to the shortlist (or removes it); the tray above
the table opens Compare. Unknown values read "Not checked" / "No estimate",
never 0.
"""

import pandas as pd
import streamlit as st

from dashboard import components as ui
from dashboard import queries
from src.ml.train import make_display_name

ss = st.session_state
region, miles = ss.region, int(ss.miles)

try:
    cars = queries.explore(region, miles)
    vehicles = queries.vehicles()
    dates = queries.data_dates(region)
    tiers = queries.outlook_tiers(tuple(vehicles.vehicle_id))
    region_table = queries.regions()
except queries.DatabaseUnavailable:
    ui.empty_state("Can't reach the database right now. Nothing is shown, so you don't see old numbers.")
    st.stop()

region_names = dict(zip(region_table.region_code, region_table.region_name))
try:
    notes = queries.score_notes()
    by_make = queries.tier_track_record_by_make()
    outlook = queries.outlook_rows(tiers, by_make, queries.tier_track_record(), notes, vehicles)
except (FileNotFoundError, KeyError):  # missing, or from another scoring run (queries.check_scoring_run)
    notes, by_make = pd.DataFrame(columns=["vehicle_id", "complaints_checked"]), None
    # The tiers still come from the database; only the files' track records are left out.
    outlook = tiers.assign(make_tier_note=None) if len(tiers) else pd.DataFrame()

checked = queries.complaints_checked(cars.vehicle_id, notes,
                                     queries.cars_with_complaints() if notes.empty else frozenset())
table = ui.explore_rows(cars, outlook, checked, ss.shortlist, by_make=by_make)

# --- header ------------------------------------------------------------------------
title_col, driving_col = st.columns([3, 2], vertical_alignment="bottom")
with title_col:
    st.html(f'<h1 class="aa-band-title" style="color:{ui.INK};margin:16px 0 0">Browse cars</h1>'
            f'<div class="aa-small" style="font-size:14px">{len(table):,} cars</div>')
with driving_col:
    with st.container(horizontal=True, horizontal_alignment="right"):
        ui.driving_popover(region_names)

# --- filters -----------------------------------------------------------------------
# Keys start with "keep_" so app.py keeps them while you visit other pages.
FILTER_KEYS = ["keep_explore_text", "keep_explore_makes", "keep_explore_years", "keep_explore_bodies",
               "keep_explore_hybrid", "keep_explore_fuel"]


def reset_filters():
    for key in FILTER_KEYS:
        ss.pop(key, None)


makes = sorted(table["make"].unique())
bodies = sorted(table[ui.COL_BODY].unique(), key=lambda b: (b.startswith("Not in"), b))
# --- one band above the table: filters on the left, sort on the right, the count below ----
if ss.get("keep_explore_sort") not in ui.SORT_OPTIONS:
    ss.keep_explore_sort = ui.COL_CAR
ss.setdefault("keep_explore_order", "asc")
band = st.container(key="filterband_explore")
with band:
    f_text, f_make, f_year, f_body, f_more, s_by, s_order = st.columns(
        [1.6, 1.2, 1.0, 1.2, 1.4, 1.3, 2.3], vertical_alignment="bottom")
with f_text:
    st.text_input("Search", key="keep_explore_text", placeholder="Search make or model", icon=":material/search:")
with f_make:
    st.multiselect("Make", makes, key="keep_explore_makes", format_func=make_display_name, placeholder="All makes")
with f_year:
    st.multiselect("Model year", sorted(table["model_year"].unique()), key="keep_explore_years",
                   placeholder="All years")
with f_body:
    st.multiselect("Body type", bodies, key="keep_explore_bodies", placeholder="All body types")
with f_more:
    extra = int(bool(ss.get("keep_explore_hybrid"))) + int(ss.get("keep_explore_fuel", ui.FUEL_ANY) != ui.FUEL_ANY)
    with st.popover(f"More filters{f' ({extra})' if extra else ''}", icon=":material/tune:", use_container_width=True):
        st.toggle("Has a hybrid trim", key="keep_explore_hybrid")
        st.selectbox("Fuel (EPA)", [ui.FUEL_ANY, ui.FUEL_REGULAR, ui.FUEL_PREMIUM], key="keep_explore_fuel")
# Sort (unknowns always last; Streamlit's header sort put them first).
with s_by:
    st.selectbox("Sort by", list(ui.SORT_OPTIONS), key="keep_explore_sort",
                 format_func=lambda c: ui.SORT_OPTIONS[c][0])
sort_column = ss.keep_explore_sort
with s_order:
    st.segmented_control("Order", ["asc", "desc"], key="keep_explore_order",
                         format_func=lambda o: ui.SORT_OPTIONS[sort_column][1 if o == "asc" else 2])

shown = ui.filter_cars(
    table,
    makes=ss.get("keep_explore_makes") or (),
    years=ss.get("keep_explore_years") or (),
    bodies=ss.get("keep_explore_bodies") or (),
    hybrid_only=ss.get("keep_explore_hybrid", False),
    fuel=ss.get("keep_explore_fuel", ui.FUEL_ANY),
    text=ss.get("keep_explore_text", ""),
)

shown = ui.sort_cars(shown, sort_column, descending=ss.keep_explore_order == "desc")
with band:
    st.html(f'<div class="aa-small" style="text-align:right">{len(shown):,} of {len(table):,} cars</div>')

# --- shortlist tray ----------------------------------------------------------------------
names = dict(zip(table.index, table[ui.COL_CAR]))
ui.shortlist_tray(names)
if ss.get("_explore_message"):
    st.html(f'<div class="aa-small" role="status" style="color:{ui.INK}">{ui.esc(ss.pop("_explore_message"))}</div>')

if shown.empty:
    ui.empty_state("No cars match these filters.")
    with st.container(horizontal=True, horizontal_alignment="center"):
        st.button("Clear the filters", on_click=reset_filters, type="primary")
    st.stop()

# --- the table -----------------------------------------------------------------------------
ss.setdefault("_explore_table_version", 0)
table_key = f"explore_table_{ss._explore_table_version}"
ss._explore_ids = list(shown.index)  # row positions -> vehicle_id for the callback


def pick_rows():
    """A ticked row adds its car to the shortlist (or removes it); then the
    table is redrawn unticked, so a tick always means "toggle this car"."""
    rows = ss[table_key].selection.rows
    shortlist_now = list(ss.shortlist)
    for pos in rows:
        shortlist_now, message = ui.toggle_shortlist(shortlist_now, ss._explore_ids[pos])
        if message:
            ss._explore_message = message
    ss.shortlist = shortlist_now
    ss._explore_table_version += 1


view = ui.explore_display(shown)
# The car name is the link to its profile (sorting used the plain name above).
# The link carries the whole state, since it opens in a new tab.
link_state = {"region": region, "miles": miles, "car": list(ss.shortlist)}
view[ui.COL_CAR] = [ui.profile_link(v, name, link_state) for v, name in zip(view.index, view[ui.COL_CAR])]
styler = view.style.map(lambda v: f"color: {ui.INK_2}" if v in ui.UNKNOWN_TEXT else "",
                        subset=[ui.COL_FUEL, ui.COL_MPG, ui.COL_RECALLS])
st.dataframe(
    styler,
    key=table_key,
    on_select=pick_rows,
    # Allowing column selection is how Streamlit turns header sorting off.
    selection_mode=["multi-row", "single-column"],
    hide_index=True,
    use_container_width=True,
    height=36 * min(len(shown), 16) + 40,
    column_config={
        ui.COL_SHORTLISTED: st.column_config.TextColumn(width=40, help="✓ = in your shortlist"),
        ui.COL_CAR: st.column_config.LinkColumn(width=220, display_text=ui.PROFILE_LINK_TEXT,
                                                help="Open this car's profile in a new tab"),
        ui.COL_FUEL: st.column_config.TextColumn(
            alignment="right", width=150,
            help=f"{ui.ESTIMATED} · cheapest to most expensive trim, at your region's latest gas price and your miles"),
        ui.COL_MPG: st.column_config.TextColumn(
            alignment="right", width=100, help=f"{ui.OBSERVED} · EPA combined MPG of the most efficient trim"),
        ui.COL_RECALLS: st.column_config.TextColumn(
            alignment="right", width=100,
            help=f"{ui.OBSERVED} · NHTSA recall campaigns. Not checked: never looked up, unknown rather than zero"),
        ui.COL_OUTLOOK: st.column_config.TextColumn(
            width=190, help=f"{ui.MODEL} · how often this make's model-years in this tier got a new recall "
                            "within 12 months, out of 10. Not a safety rating"),
    },
)
st.html(f'<div class="aa-small">Tick a row to add that car to your shortlist, or to take it off. '
        f"Fuel per year: {ui.ESTIMATED}, {ui.esc(ui.region_label(region, region_names))}, {ui.miles_label(miles)}, "
        f"gas prices week of {ui.fmt_date(dates['prices_to'])} · Recalls: {ui.OBSERVED}, NHTSA to "
        f"{ui.fmt_date(dates['recalls_to'])} · Recall outlook: {ui.MODEL}, as of {ui.fmt_date(dates['outlook_as_of'])}"
        "</div>")
if len(outlook):
    shown_notes = (outlook[outlook.vehicle_id.isin(shown.index)].dropna(subset=["make_tier_note"])
                   .drop_duplicates("make"))
    if len(shown_notes):
        st.html('<div class="aa-small" style="margin-top:6px">'
                + "<br>".join(f"† {ui.esc(n)}" for n in shown_notes.make_tier_note) + "</div>")
