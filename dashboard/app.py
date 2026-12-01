"""AutoAtlas dashboard: navigation, theme, context bar and shortlist.

Run from the repository root (so .streamlit/config.toml is picked up):

    DATABASE_URL=postgresql://postgres:postgres@localhost:5432/autoatlas \\
        streamlit run dashboard/app.py

State (docs/dashboard_plan.md, "State"): the shortlist, region, miles and the
chosen trim per car live in st.session_state and are mirrored in
st.query_params, so a copied link reopens the same comparison.

    session_state key   query param   value
    region              region        EIA region code, default NUS
    miles               miles         miles per year, default 15000
    shortlist           car           vehicle_id, repeated, at most 4
    trims               trim          EPA configuration id, repeated
    profile             profile       vehicle_id shown on the Car profile page
"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import streamlit as st  # noqa: E402

from dashboard import components as ui  # noqa: E402
from dashboard import queries  # noqa: E402

# Not "pages/": Streamlit treats a folder of that name as its old auto-discovered
# multipage app and would run a deep link like /compare without this file.
PAGES = Path(__file__).resolve().parent / "views"
MAX_MILES = 100_000

st.set_page_config(page_title="AutoAtlas", page_icon=":material/directions_car:", layout="wide")
ui.inject_css()


def database_error():
    st.error("Can't reach the database right now. Check that it is running and DATABASE_URL is set, "
             "then reload the page.", icon=":material/cloud_off:")
    st.stop()


try:
    region_table = queries.regions()
    vehicle_table = queries.vehicles()
except queries.DatabaseUnavailable:
    database_error()

region_names = dict(zip(region_table["region_code"], region_table["region_name"]))
vehicle_ids = set(vehicle_table["vehicle_id"])
labels = {
    r.vehicle_id: ui.car_name(r.make, r.model, r.model_year) for r in vehicle_table.itertuples()
}


# --- state: read the link once per session, then mirror state into it -------
def read_link_once():
    if st.session_state.get("_state_ready"):
        return
    params = st.query_params
    region = params.get("region", ui.DEFAULT_REGION)
    st.session_state.region = region if region in region_names else ui.DEFAULT_REGION
    try:
        miles = int(params.get("miles", ui.DEFAULT_MILES))
    except ValueError:
        miles = ui.DEFAULT_MILES
    st.session_state.miles = miles if 0 <= miles <= MAX_MILES else ui.DEFAULT_MILES
    cars = [c for c in dict.fromkeys(params.get_all("car")) if c in vehicle_ids]
    st.session_state.shortlist = cars[: ui.MAX_SHORTLIST]
    # Trim ids from a link are matched to their car on the Compare page.
    st.session_state.trims = {}
    st.session_state.trim_ids_from_link = {int(t) for t in params.get_all("trim") if t.isdigit()}
    profile = params.get("profile")
    st.session_state.profile = profile if profile in vehicle_ids else None
    st.session_state._state_ready = True


def write_link():
    shortlist = st.session_state.shortlist
    trims = [str(t) for vid, t in st.session_state.trims.items() if vid in shortlist and t is not None]
    # Trims from a link that the Compare page has not matched to a car yet stay in the link.
    trims += [str(t) for t in sorted(st.session_state.trim_ids_from_link) if str(t) not in trims]
    params = {"region": st.session_state.region, "miles": str(st.session_state.miles),
              "car": shortlist, "trim": trims}
    if st.session_state.get("profile"):
        params["profile"] = st.session_state.profile
    st.query_params.from_dict(params)


read_link_once()

# Streamlit forgets a widget's value when its page isn't shown. Pages give
# widgets they want kept (like Explore's filters) a "keep_" key; re-saving
# them here on every run keeps them while you visit other pages.
for _key in [k for k in st.session_state if str(k).startswith("keep_")]:
    st.session_state[_key] = st.session_state[_key]

# --- navigation ----------------------------------------------------------------
pages = [
    st.Page(PAGES / "explore.py", title="Explore", icon=":material/table_rows:", default=True),
    st.Page(PAGES / "compare.py", title="Compare", icon=":material/view_column:"),
    st.Page(PAGES / "fuel_costs.py", title="Fuel costs", icon=":material/local_gas_station:"),
    st.Page(PAGES / "data_methods.py", title="Data and methods", icon=":material/fact_check:"),
    # Opens from Explore and Compare; not in the menu.
    st.Page(PAGES / "car_profile.py", title="Car profile", icon=":material/directions_car:",
            url_path="car", visibility="hidden"),
]
page = st.navigation(pages)

with st.sidebar:
    st.caption("AutoAtlas · compare 2020–2025 cars")

# --- context bar (every page) ----------------------------------------------
# region / miles / shortlist are plain session state that pages read and write.
# The widgets have their own "ctx_" keys, filled from that state on every run
# and copied back when you change them. (A widget's own state is reset when
# the page changes, e.g. after Explore's "Compare →", so it can't be the store.)
CONTEXT_WIDGETS = {"ctx_region": "region", "ctx_miles": "miles", "ctx_shortlist": "shortlist"}
for _widget, _state in CONTEXT_WIDGETS.items():
    st.session_state[_widget] = st.session_state[_state]


def save_context(widget):
    st.session_state[CONTEXT_WIDGETS[widget]] = st.session_state[widget]


with st.container():
    c_region, c_miles, c_list = st.columns([2, 1.3, 5], gap="small", vertical_alignment="bottom")
    with c_region:
        st.selectbox(
            "Region", options=list(region_names), key="ctx_region",
            on_change=save_context, args=("ctx_region",),
            format_func=lambda code: "U.S. average" if code == "NUS" else region_names[code],
            help="Gas prices come from EIA for this region.",
        )
    with c_miles:
        st.number_input(
            "Miles per year", key="ctx_miles", min_value=0, max_value=MAX_MILES, step=1_000,
            on_change=save_context, args=("ctx_miles",),
            help="15,000 is EPA's assumption.",
        )
    with c_list:
        st.multiselect(
            f"Shortlist (up to {ui.MAX_SHORTLIST} cars)", options=list(labels), key="ctx_shortlist",
            on_change=save_context, args=("ctx_shortlist",),
            format_func=labels.get, max_selections=ui.MAX_SHORTLIST,
            placeholder="Add a car, e.g. 2021 Toyota RAV4",
        )
    try:
        dates = queries.data_dates(st.session_state.region)
        st.html(
            '<div class="aa-context">'
            f"Gas prices: week of {ui.fmt_date(dates['prices_to'])} · "
            f"NHTSA recalls to {ui.fmt_date(dates['recalls_to'])} · "
            f"NHTSA complaints to {ui.fmt_date(dates['complaints_to'])} · "
            f"Recall outlook as of {ui.fmt_date(dates['outlook_as_of'])}"
            "</div>"
        )
    except queries.DatabaseUnavailable:
        database_error()
    st.divider()

write_link()
page.run()
