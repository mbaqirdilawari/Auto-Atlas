"""Fuel costs (docs/dashboard_plan.md, "Fuel costs").

Weekly EIA gas prices for the chosen region against the U.S. average, and a
calculator for the shortlisted cars: yearly and monthly cost, and what a
$0.50 rise in the gas price would add each year.
"""

import altair as alt
import pandas as pd
import streamlit as st

from dashboard import components as ui
from dashboard import queries

ss = st.session_state
region = ss.region

st.title("Fuel costs")

try:
    history = queries.gas_price_history(region)
    latest = queries.latest_prices(region)
    region_names = queries.regions().set_index("region_code")["region_name"]
except queries.DatabaseUnavailable:
    st.error("Can't reach the database right now. Nothing below is shown, so you don't see old numbers.",
             icon=":material/cloud_off:")
    st.stop()

region_label = "U.S. average" if region == "NUS" else region_names.get(region, region)
PRODUCTS = {"EPMR": "Regular", "EPMP": "Premium"}
FUEL_PRODUCT = {"Regular Gasoline": "EPMR", "Premium Gasoline": "EPMP"}

# --- price history ------------------------------------------------------------
if history.empty:
    st.info(f"No EIA gas prices for {region_label}.", icon=":material/info:")
else:
    last_week = pd.to_datetime(history.week_date).max()
    span = st.segmented_control("Period", ["1 year", "3 years", "All"], default="3 years", key="keep_fuel_span")
    years = {"1 year": 1, "3 years": 3}.get(span)
    data = history.assign(
        week_date=pd.to_datetime(history.week_date),
        area=history.region_code.map(lambda c: "U.S. average" if c == "NUS" else region_label),
        fuel=history.product_code.map(PRODUCTS),
    )
    if years:
        data = data[data.week_date > last_week - pd.DateOffset(years=years)]
    data["series"] = data.fuel + ", " + data.area
    ends = data[data.week_date == data.week_date.max()].assign(
        label=lambda d: d.fuel + " · " + d.area + " $" + d.price_usd_per_gal.map("{:.2f}".format))
    order = [s for s in [f"Regular, {region_label}", f"Premium, {region_label}",
                         "Regular, U.S. average", "Premium, U.S. average"] if s in set(data.series)]
    color = alt.Color("fuel:N", scale=alt.Scale(domain=["Regular", "Premium"], range=[ui.INK, "#8A94A6"]),
                      legend=alt.Legend(title=None, orient="top"))
    dash = alt.StrokeDash("area:N", scale=alt.Scale(domain=[region_label, "U.S. average"], range=[[1, 0], [5, 4]]),
                          legend=alt.Legend(title=None, orient="top") if region != "NUS" else None)
    lines = alt.Chart(data).mark_line(strokeWidth=2).encode(
        x=alt.X("week_date:T", title=None, axis=alt.Axis(format="%b %Y")),
        y=alt.Y("price_usd_per_gal:Q", title="$ per gallon", scale=alt.Scale(zero=False),
                axis=alt.Axis(format="$.2f")),
        color=color, strokeDash=dash, detail="series:N",
        tooltip=[alt.Tooltip("week_date:T", title="Week of", format="%b %d, %Y"),
                 alt.Tooltip("series:N", title="Price"),
                 alt.Tooltip("price_usd_per_gal:Q", title="$/gal", format="$.3f")])
    labels = alt.Chart(ends).mark_text(align="left", dx=6, fontSize=12, color=ui.INK_2).encode(
        x="week_date:T", y="price_usd_per_gal:Q", text="label:N")
    title = (f"How have gas prices moved in {region_label}?" if region != "NUS"
             else "How have U.S. gas prices moved?")
    st.altair_chart(
        alt.layer(lines, labels).properties(
            height=300, padding={"right": 220},
            title=alt.TitleParams(title, subtitle=f"{ui.OBSERVED} · EIA weekly retail prices, "
                                  f"to the week of {ui.fmt_date(last_week)}"
                                  + ("" if region == "NUS" else ". Dashed: U.S. average"))),
        use_container_width=True)

st.divider()

# --- calculator ------------------------------------------------------------------
st.subheader("What would your shortlisted cars cost to fuel?")


def save_miles():
    ss.miles = ss.fuel_miles


ss.fuel_miles = ss.miles
c_miles, c_regular, c_premium, c_reset = st.columns([1.3, 1.3, 1.3, 1.6], vertical_alignment="bottom")
with c_miles:
    st.number_input("Miles per year", key="fuel_miles", min_value=0, max_value=100_000, step=1_000,
                    on_change=save_miles, help="The same miles as the bar at the top of the page.")
prices = {}
edited = False
for col, code in ((c_regular, "EPMR"), (c_premium, "EPMP")):
    default, week = latest.get(code, (None, None))
    key = f"keep_price_{code}_{region}"
    with col:
        if default is None:
            st.text_input(f"{PRODUCTS[code]} $/gal", value="No EIA price", disabled=True)
            prices[code] = None
            continue
        if key not in ss:
            ss[key] = round(float(default), 2)
        st.number_input(f"{PRODUCTS[code]} $/gal", key=key, min_value=0.0, max_value=20.0, step=0.05,
                        format="%.2f", help=f"Latest EIA price for {region_label}: ${default:.3f} "
                                            f"(week of {ui.fmt_date(week)}). Change it to try your own.")
        prices[code] = ss[key]
        edited |= abs(ss[key] - round(float(default), 2)) > 1e-9


def reset_prices():
    for code in PRODUCTS:
        ss.pop(f"keep_price_{code}_{region}", None)


with c_reset:
    st.button("Use the latest EIA prices", on_click=reset_prices, disabled=not edited, type="tertiary",
              icon=":material/restart_alt:")

miles = int(ss.miles)
shortlist = list(ss.shortlist)
if not shortlist:
    st.info(f"Add up to {ui.MAX_SHORTLIST} cars to your shortlist (the box at the top, or Explore) "
            "to see what they cost to fuel.", icon=":material/playlist_add:")
    st.stop()

try:
    cars = queries.comparison(tuple(shortlist), region, miles).set_index("vehicle_id")
    trims = queries.trims(tuple(shortlist), region, miles)
except queries.DatabaseUnavailable:
    st.error("Can't reach the database right now.", icon=":material/cloud_off:")
    st.stop()

basis = "your prices" if edited else f"EIA prices for {region_label}"
rows = []
for vid in shortlist:
    name = ui.car_name(cars.at[vid, "make"], cars.at[vid, "model"], cars.at[vid, "model_year"])
    car_trims = trims[trims.vehicle_id == vid]
    chosen = ss.get("trims", {}).get(vid)
    if vid not in ss.get("trims", {}):  # a trim from a shared link that Compare hasn't matched yet
        from_link = [t for t in car_trims.epa_id if t in ss.get("trim_ids_from_link", set())]
        chosen = from_link[0] if from_link else None
    if chosen in set(car_trims.epa_id):
        car_trims = car_trims[car_trims.epa_id == chosen]
        trim_text = car_trims.variant.iloc[0]
    else:
        trim_text = f"All {len(car_trims)} trims" if len(car_trims) else "No EPA data"
    costs, extras = [], []
    for t in car_trims.itertuples():
        price = prices.get(FUEL_PRODUCT.get(t.fuel_type))
        if t.efficiency_unit != "MPG":
            continue
        cost = ui.fuel_cost(miles, t.combined_efficiency, price)
        if cost is not None:
            costs.append(cost)
            extras.append(ui.extra_cost_for_rise(miles, t.combined_efficiency))
    if costs:
        yearly = ui.money_range(min(costs), max(costs))
        monthly = ui.money_range(min(costs) / 12, max(costs) / 12)
        extra = ui.money_range(min(extras), max(extras))
    else:
        yearly = monthly = extra = "No estimate"
    rows.append((name, trim_text, yearly, monthly, extra))

head = "".join(f'<th scope="col">{h}</th>' for h in
               ["Car", "Trim", "Per year", "Per month", f"If gas goes up ${ui.PRICE_RISE:.2f}"])
body = "".join(
    f"<tr><td><strong>{ui.esc(n)}</strong></td><td class='aa-sub'>{ui.esc(t)}</td>"
    f"<td class='aa-num'>{ui.esc(y)}</td><td class='aa-num'>{ui.esc(m)}</td>"
    f"<td class='aa-num'>{ui.esc(e if e == 'No estimate' else e + ' more a year')}</td></tr>"
    for n, t, y, m, e in rows)
st.html(f'<div>{ui.provenance(ui.ESTIMATED)} <span class="aa-group-meta">{ui.fmt_miles(miles)}, {basis}. '
        "Uses the trim you picked on Compare, otherwise the range across trims. Not a forecast.</span></div>"
        f'<table class="aa-table" style="margin-top:8px"><colgroup><col style="width:22%"><col style="width:30%">'
        f"<col><col><col></colgroup><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>")
