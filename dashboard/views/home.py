"""Home: the start page (docs/dashboard_design.md, "Home" and "Visual identity").

A full-width teal band with the slogan, a car search and the annotated line
drawing of the featured car (the 2021 Toyota RAV4 until the user picks one),
whose notes are computed live. Below it, three short value columns.
"""

import streamlit as st

from dashboard import components as ui
from dashboard import queries

ss = st.session_state

try:
    vehicles = queries.vehicles()
    region_table = queries.regions()
except queries.DatabaseUnavailable:
    ui.empty_state("Can't reach the database right now. Check that it is running, then reload the page.")
    st.stop()

labels = {r.vehicle_id: ui.car_name(r.make, r.model, r.model_year) for r in vehicles.itertuples()}
region_names = dict(zip(region_table.region_code, region_table.region_name))

# --- the band ----------------------------------------------------------------------
with st.container(key="band_home"):
    left, right = st.columns([5, 6], gap="large", vertical_alignment="center")
    with left:
        st.html(f'<div class="aa-eyebrow">{ui.esc(ui.home_eyebrow(vehicles))}</div>'
                '<h1 class="aa-slogan">Compare cars on what happens after you buy.</h1>'
                '<div class="aa-lede">Fuel costs where you live, every recall, and an honest recall outlook, '
                "from EPA, NHTSA and EIA data.</div>")
        picked = ui.car_search(labels, key="home")
        ui.popular_buttons(labels, key="home")
    with right:
        featured = picked[0] if picked else (ui.FEATURED_CAR if ui.FEATURED_CAR in labels else next(iter(labels)))
        try:
            notes = ui.car_notes(featured, ss.region, ss.miles)
        except queries.DatabaseUnavailable:
            notes = []
        st.html(f'<div class="aa-band-sub" style="text-align:right">{ui.esc(labels[featured])} · '
                f"{ui.esc(ui.driving_label(ui.region_label(ss.region, region_names), ss.miles))}</div>"
                + ui.annotated_car_html(notes, title=f"Line drawing of a crossover, with notes for the {labels[featured]}"))

# --- below the band ------------------------------------------------------------------
st.html('<div style="height:40px"></div>')
VALUES = [
    ("local_gas_station", "Cost to drive", "Your region, your miles, every trim."),
    ("build", "Recall history", "Every recall since launch, with the fix."),
    ("insights", "Recall outlook", "Shown with its real track record."),
]
for col, (icon, title, line) in zip(st.columns(3, gap="large"), VALUES):
    col.html(f'<div class="aa-icon" style="font-size:24px;color:{ui.ACCENT}" aria-hidden="true">{icon}</div>'
             f'<div class="aa-value-title">{ui.esc(title)}</div><div class="aa-small" style="font-size:14px">'
             f"{ui.esc(line)}</div>")
