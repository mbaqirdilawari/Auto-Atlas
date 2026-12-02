"""AutoAtlas dashboard: navigation, logo, link state, page frame and footer.

Run from the repository root (so .streamlit/config.toml is picked up):

    DATABASE_URL=postgresql://postgres:postgres@localhost:5432/autoatlas \\
        streamlit run dashboard/app.py

Look: docs/dashboard_design.md. Data rules: docs/dashboard_plan.md.

State: the shortlist, region, miles, gas change and the chosen trim per car
live in st.session_state and are mirrored in st.query_params, so a copied
link reopens the same comparison.

    session_state key   query param   value
    region              region        EIA region code, default NUS
    miles               miles         miles per year, default 15000, at most 40000
    gas                 gas           gas price change in $/gal, -1.00 to +2.00, default 0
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

HERE = Path(__file__).resolve().parent
# Not "pages/": Streamlit treats a folder of that name as its old auto-discovered
# multipage app and would run a deep link like /compare without this file.
PAGES = HERE / "views"
STATIC = HERE / "static"

st.set_page_config(page_title="AutoAtlas", page_icon=str(STATIC / "autoatlas-icon-32.png"), layout="wide",
                   initial_sidebar_state="collapsed")
st.logo(str(STATIC / "autoatlas-logo.svg"), size="large", link=None)
ui.inject_css()


def database_error():
    st.error("Can't reach the database right now. Check that it is running and DATABASE_URL is set, "
             "then reload the page.", icon=":material/cloud_off:")
    st.stop()


# Checked on every run, before any cached query: cached results must never be
# shown as if they were current when the database is down.
if not queries.database_reachable():
    database_error()

try:
    region_table = queries.regions()
    vehicle_table = queries.vehicles()
except queries.DatabaseUnavailable:
    database_error()

region_names = dict(zip(region_table["region_code"], region_table["region_name"]))
vehicle_ids = set(vehicle_table["vehicle_id"])


# --- state: read the link once per session, then mirror state into it -------
def read_link_once():
    ss = st.session_state
    if ss.get("_state_ready"):
        return
    params = st.query_params
    region = params.get("region", ui.DEFAULT_REGION)
    ss.region = region if region in region_names else ui.DEFAULT_REGION
    ss.miles = ui.clamp_miles(params.get("miles"))
    ss.gas = ui.parse_gas(params.get("gas"))
    cars = [c for c in dict.fromkeys(params.get_all("car")) if c in vehicle_ids]
    ss.shortlist = cars[: ui.MAX_SHORTLIST]
    # Trim ids from a link are matched to their car on the Compare page.
    ss.trims = {}
    ss.trim_ids_from_link = {int(t) for t in params.get_all("trim") if t.isdigit()}
    profile = params.get("profile")
    ss.profile = profile if profile in vehicle_ids else None
    ss._state_ready = True


def write_link():
    ss = st.session_state
    shortlist = ss.shortlist
    trims = [str(t) for vid, t in ss.trims.items() if vid in shortlist and t is not None]
    # Trims from a link that the Compare page has not matched to a car yet stay in the link.
    trims += [str(t) for t in sorted(ss.trim_ids_from_link) if str(t) not in trims]
    params = {"region": ss.region, "miles": str(ss.miles), "car": shortlist, "trim": trims}
    if ss.get("gas"):
        params["gas"] = f"{ss.gas:.2f}"
    if ss.get("profile"):
        params["profile"] = ss.profile
    st.query_params.from_dict(params)


read_link_once()

# Streamlit forgets a widget's value when its page isn't shown. Pages give
# widgets they want kept (like Browse's filters) a "keep_" key; re-saving
# them here on every run keeps them while you visit other pages.
for _key in [k for k in st.session_state if str(k).startswith("keep_")]:
    st.session_state[_key] = st.session_state[_key]

# --- navigation (top, no sidebar) ----------------------------------------------
# Old links (from before the redesign) open the new pages instead of "Page not
# found". The link's region, miles and cars are already in session state, and
# write_link() puts them back into the new page's address.
def _forward(path):
    def forward():
        st.switch_page(path)
    return forward



pages = [
    st.Page(PAGES / "home.py", title="Home", icon=":material/home:", default=True),
    st.Page(PAGES / "compare.py", title="Compare", icon=":material/view_column:"),
    st.Page(PAGES / "explore.py", title="Browse cars", icon=":material/table_rows:", url_path="browse"),
    st.Page(PAGES / "fuel_costs.py", title="Fuel costs", icon=":material/local_gas_station:"),
    st.Page(PAGES / "data_methods.py", title="About the data", icon=":material/fact_check:", url_path="about"),
    # Opens from Browse cars and Compare; not in the menu.
    st.Page(PAGES / "car_profile.py", title="Car profile", icon=":material/directions_car:",
            url_path="car", visibility="hidden"),
    st.Page(_forward("views/explore.py"), title="Browse cars", url_path="explore", visibility="hidden"),
    st.Page(_forward("views/data_methods.py"), title="About the data", url_path="data_methods",
            visibility="hidden"),
]
page = st.navigation(pages, position="top")
st.set_page_config(page_title=f"{page.title} · AutoAtlas")

try:
    dates = queries.data_dates(st.session_state.region)
except queries.DatabaseUnavailable:
    database_error()

write_link()

# The page and the footer are separate keyed containers: the footer is drawn
# first, so a page that stops early (st.stop for an empty state) still has it.
page_box = st.container(key="page")
with st.container(key="footer"):
    ui.footer(dates)
with page_box:
    page.run()
