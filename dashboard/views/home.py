"""Home: the start page (docs/dashboard_design.md, "Home").

A two-column hero (the slogan, a car search and "Compare" on the left, the
car on the right), popular comparisons, and three short value columns.
"""

import streamlit as st

from dashboard import components as ui
from dashboard import queries

try:
    vehicles = queries.vehicles()
except queries.DatabaseUnavailable:
    st.error("Can't reach the database right now.", icon=":material/cloud_off:")
    st.stop()

labels = {r.vehicle_id: ui.car_name(r.make, r.model, r.model_year) for r in vehicles.itertuples()}

# --- hero ----------------------------------------------------------------------------
st.html('<div style="height:32px"></div>')
left, right = st.columns([5, 6], gap="large", vertical_alignment="center")
with left:
    st.html(f'<div class="aa-eyebrow">{ui.esc(ui.home_eyebrow(vehicles))}</div>'
            '<h1 class="aa-slogan">Compare cars on what happens after you buy.</h1>'
            '<div class="aa-lede">Fuel costs where you live, every recall, and an honest recall outlook, '
            "from EPA, NHTSA and EIA data.</div>")
    ui.car_search(labels, key="home")
with right:
    st.html('<img src="app/static/clay-car.svg" alt="A clay model of a crossover car" '
            'style="width:100%;height:340px;object-fit:contain;display:block">')

# --- below the hero ----------------------------------------------------------------------
ui.popular_buttons(labels, key="home")

st.html('<div style="height:48px"></div>')
VALUES = [
    ("local_gas_station", "Cost to drive", "Your region, your miles, every trim."),
    ("build", "Recall history", "Every recall since launch, with the fix."),
    ("insights", "Recall outlook", "Shown with its real track record."),
]
for col, (icon, title, line) in zip(st.columns(3, gap="large"), VALUES):
    col.html(f'<div class="aa-icon" style="font-size:24px;color:{ui.ACCENT}" aria-hidden="true">{icon}</div>'
             f'<div class="aa-value-title">{ui.esc(title)}</div><div class="aa-small" style="font-size:14px">'
             f"{ui.esc(line)}</div>")
