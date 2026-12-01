"""Explore: every car in one sortable table (docs/dashboard_plan.md, "Explore").

Filters (make, year, body type, hybrid, premium fuel) sit above the table.
Ticking a row adds that car to the shortlist (or removes it if it is already
there); the shortlist bar's "Compare →" opens the Compare page.

Numbers stay numbers in the table so every column sorts correctly. Unknown
values are shown as "Not checked" or "No estimate", never as 0.
"""

from urllib.parse import urlencode

import pandas as pd
import streamlit as st

from dashboard import components as ui
from dashboard import queries
from src.ml.train import make_display_name

ss = st.session_state
region, miles = ss.region, int(ss.miles)

st.title("Explore")

try:
    with st.spinner("Loading every car…"):
        cars = queries.explore(region, miles)
        vehicles = queries.vehicles()
        dates = queries.data_dates(region)
        tiers = queries.outlook_tiers(tuple(vehicles.vehicle_id))
except queries.DatabaseUnavailable:
    st.error("Can't reach the database right now. Nothing below is shown, so you don't see old numbers.",
             icon=":material/cloud_off:")
    st.stop()

try:
    notes = queries.score_notes()
    outlook = queries.outlook_rows(
        tiers, queries.tier_track_record_by_make(), queries.tier_track_record(), notes, vehicles)
except (FileNotFoundError, KeyError):
    notes = pd.DataFrame(columns=["vehicle_id", "complaints_checked"])
    outlook = pd.DataFrame()

checked = queries.complaints_checked(cars.vehicle_id, notes)
table = ui.explore_rows(cars, outlook, checked, ss.shortlist)

# --- filters ---------------------------------------------------------------
# Keys start with "keep_" so app.py keeps them while you visit other pages.
FILTER_KEYS = ["keep_explore_makes", "keep_explore_years", "keep_explore_bodies",
               "keep_explore_hybrid", "keep_explore_fuel"]


def reset_filters():
    for key in FILTER_KEYS:
        ss.pop(key, None)


makes = sorted(table["make"].unique())
bodies = sorted(table[ui.COL_BODY].unique(), key=lambda b: (b.startswith("Body type"), b))
f_make, f_year, f_body, f_hybrid, f_fuel = st.columns([2, 1.6, 2, 1.4, 1.6], vertical_alignment="bottom")
with f_make:
    st.multiselect("Make", makes, key="keep_explore_makes", format_func=make_display_name, placeholder="All makes")
with f_year:
    st.multiselect("Model year", sorted(table["model_year"].unique()), key="keep_explore_years",
                   placeholder="All years")
with f_body:
    st.multiselect("Body type", bodies, key="keep_explore_bodies", placeholder="All body types")
with f_hybrid:
    st.toggle("Has a hybrid trim", key="keep_explore_hybrid")
with f_fuel:
    st.selectbox("Fuel (EPA)", [ui.FUEL_ANY, ui.FUEL_REGULAR, ui.FUEL_PREMIUM], key="keep_explore_fuel")

shown = ui.filter_cars(
    table,
    makes=ss.get("keep_explore_makes") or (),
    years=ss.get("keep_explore_years") or (),
    bodies=ss.get("keep_explore_bodies") or (),
    hybrid_only=ss.get("keep_explore_hybrid", False),
    fuel=ss.get("keep_explore_fuel", ui.FUEL_ANY),
)

# --- shortlist bar ---------------------------------------------------------
shortlist = list(ss.shortlist)
names = dict(zip(table.index, table[ui.COL_CAR]))
bar_left, bar_right = st.columns([5, 1.2], vertical_alignment="center")
with bar_left:
    if shortlist:
        st.markdown(f"**Shortlist ({len(shortlist)} of {ui.MAX_SHORTLIST}):** "
                    + " · ".join(names.get(v, v) for v in shortlist))
    else:
        st.markdown(f"**Shortlist:** empty. Tick up to {ui.MAX_SHORTLIST} cars in the table to compare them.")
with bar_right:
    if st.button("Compare →", type="primary", disabled=not shortlist, use_container_width=True):
        st.switch_page("views/compare.py")

if ss.get("_explore_message"):
    st.warning(ss.pop("_explore_message"), icon=":material/playlist_remove:")

# --- the table ---------------------------------------------------------------
region_label = "U.S. average" if region == "NUS" else (
    queries.regions().set_index("region_code")["region_name"].get(region, region))
st.html(
    '<div class="aa-context">'
    f"{len(shown):,} of {len(table):,} cars · "
    f"Best MPG: {ui.OBSERVED}, EPA · "
    f"Fuel $/yr: {ui.ESTIMATED}, {region_label}, {ui.fmt_miles(miles)}, "
    f"gas prices week of {ui.fmt_date(dates['prices_to'])} · "
    f"Recalls: {ui.OBSERVED}, NHTSA to {ui.fmt_date(dates['recalls_to'])} · "
    f"Complaints: {ui.OBSERVED}, NHTSA to {ui.fmt_date(dates['complaints_to'])} · "
    f"Recall outlook: {ui.MODEL}, as of {ui.fmt_date(dates['outlook_as_of'])}"
    "</div>"
)

if shown.empty:
    st.info("No cars match these filters.", icon=":material/filter_alt_off:")
    st.button("Clear the filters", on_click=reset_filters)
    st.stop()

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


# st.dataframe draws a missing cell as "None" and ignores the Styler's text for
# it, but it does show the Styler's text for any other value. So unknowns are
# stored as UNKNOWN (below every real value, so they sort together at one end)
# and shown as "Not checked" / "No estimate". They are never shown as 0.
UNKNOWN = -1.0
NUMERIC = [ui.COL_MPG, ui.COL_COST_LOW, ui.COL_COST_HIGH, ui.COL_RECALLS, ui.COL_COMPLAINTS]


def shown_as(fmt, unknown_text):
    return lambda v: unknown_text if v == UNKNOWN else fmt.format(v)


view = shown[ui.EXPLORE_COLUMNS].copy()
view[NUMERIC] = view[NUMERIC].fillna(UNKNOWN)
# The profile link carries the whole state, since it opens in a new tab.
link_state = {"region": region, "miles": miles, "car": list(ss.shortlist)}
view.insert(2, "Profile", [f"car?{urlencode(link_state | {'profile': v}, doseq=True)}" for v in view.index])
styler = (
    view.style
    .format(shown_as("{:g}", "No EPA data"), subset=[ui.COL_MPG])
    .format(shown_as("${:,.0f}", "No estimate"), subset=[ui.COL_COST_LOW, ui.COL_COST_HIGH])
    .format(shown_as("{:,.0f}", ui.NOT_CHECKED), subset=[ui.COL_RECALLS, ui.COL_COMPLAINTS])
    .map(lambda v: f"color: {ui.INK_2}" if v == UNKNOWN else "", subset=NUMERIC)
)
st.dataframe(
    styler,
    key=table_key,
    on_select=pick_rows,
    selection_mode="multi-row",
    hide_index=True,
    use_container_width=True,
    height=36 * min(len(shown), 18) + 40,
    column_config={
        ui.COL_SHORTLISTED: st.column_config.TextColumn(width=40, help="✓ = in your shortlist"),
        ui.COL_CAR: st.column_config.TextColumn(width=150),
        "Profile": st.column_config.LinkColumn(width=56, display_text="Open ↗",
                                               help="Open this car's profile in a new tab"),
        ui.COL_BODY: st.column_config.TextColumn(width=110, help="EPA vehicle class"),
        ui.COL_MPG: st.column_config.Column(
            width=85, help="Observed · EPA combined MPG of the most efficient trim"),
        ui.COL_COST_LOW: st.column_config.Column(
            width=95, help="Estimated · cheapest trim to fuel, at your region's latest gas price and your miles"),
        ui.COL_COST_HIGH: st.column_config.Column(
            width=95, help="Estimated · most expensive trim to fuel, at your region's latest gas price and your miles"),
        ui.COL_RECALLS: st.column_config.Column(
            width=90, help="Observed · NHTSA recall campaigns. Not checked = this car was never looked up, not zero"),
        ui.COL_COMPLAINTS: st.column_config.Column(
            width=110, help="Observed · NHTSA owner complaints in the last 12 months of data. Reports, not failure rates"),
        ui.COL_OUTLOOK: st.column_config.Column(
            width=130, help="Model · how a new recall soon compares with other cars. Not a safety rating"),
    },
)
st.caption("Tick a row to add that car to your shortlist, or to take it off if it's already there. "
           "Click a column name to sort.")

# --- notes -------------------------------------------------------------------
footnotes = []
if len(outlook):
    shown_notes = (outlook[outlook.vehicle_id.isin(shown.index)]
                   .dropna(subset=["make_tier_note"]).drop_duplicates("make"))
    footnotes += [f"† {note}" for note in shown_notes.make_tier_note]
footnotes.append(ui.COMPLAINTS_CAVEAT)
footnotes.append(ui.OUTLOOK_FOOTER)
st.caption("  \n".join(footnotes))
