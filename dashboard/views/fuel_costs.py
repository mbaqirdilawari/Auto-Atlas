"""Fuel costs (docs/dashboard_design.md, "Fuel costs").

The lead chart answers "How have gas prices changed where you live?": your
region against the U.S. average, regular and premium. The shortlist part is
one sentence and a small table, with a link to Compare's cost race.
"""

import altair as alt
import pandas as pd
import streamlit as st

from dashboard import components as ui
from dashboard import queries

ss = st.session_state
region, miles = ss.region, int(ss.miles)

try:
    history = queries.gas_price_history(region)
    region_table = queries.regions()
    vehicles = queries.vehicles()
except queries.DatabaseUnavailable:
    ui.empty_state("Can't reach the database right now. Nothing is shown, so you don't see old numbers.")
    st.stop()

region_names = dict(zip(region_table.region_code, region_table.region_name))
region_text = ui.region_label(region, region_names)
labels = {r.vehicle_id: ui.car_name(r.make, r.model, r.model_year) for r in vehicles.itertuples()}
PRODUCTS = {"EPMR": "Regular", "EPMP": "Premium"}

# --- header ---------------------------------------------------------------------------
title_col, driving_col = st.columns([3, 2], vertical_alignment="bottom")
with title_col:
    st.html(f'<h1 class="aa-band-title" style="color:{ui.INK};margin:16px 0 0">Fuel costs</h1>')
with driving_col:
    with st.container(horizontal=True, horizontal_alignment="right"):
        ui.driving_popover(region_names, key_prefix="fuel_pop")

# --- gas prices ---------------------------------------------------------------------------
with st.container(key="sectioncard_gas"):
    ui.section_card_header("Gas prices", "local_gas_station", "gas")
    ui.answer("How have gas prices changed where you live?")
    if history.empty:
        ui.empty_state(f"EIA has no gas prices for {region_text}.")
    else:
        data = history.assign(week_date=pd.to_datetime(history.week_date),
                              area=history.region_code.map(lambda c: "U.S. average" if c == "NUS" else region_text),
                              fuel=history.product_code.map(PRODUCTS))
        last_week = data.week_date.max()
        span = st.segmented_control("Period", ["1 year", "3 years", "All"], default="3 years", key="keep_fuel_span",
                                    label_visibility="collapsed")
        years = {"1 year": 1, "3 years": 3}.get(span)
        if years:
            data = data[data.week_date > last_week - pd.DateOffset(years=years)]
        data["series"] = data.fuel + ", " + data.area
        ends = data[data.week_date == data.week_date.max()].assign(
            label=lambda d: d.fuel + " · " + d.area + " $" + d.price_usd_per_gal.map("{:.2f}".format))
        # No legend: the end labels name every line. On a phone, where they are hidden,
        # a one-line key under the chart does it instead.
        color = alt.Color("fuel:N", scale=alt.Scale(domain=["Regular", "Premium"], range=[ui.INK, ui.PREMIUM_LINE]),
                          legend=None)
        dash = alt.StrokeDash("area:N", scale=alt.Scale(domain=[region_text, "U.S. average"], range=[[1, 0], [5, 4]]),
                              legend=None)
        lines = alt.Chart(data).mark_line(strokeWidth=2).encode(
            x=alt.X("week_date:T", title=None, axis=alt.Axis(format="%b %Y", grid=False, labelOverlap=True,
                                                             labelSeparation=8)),
            y=alt.Y("price_usd_per_gal:Q", title=None, scale=alt.Scale(zero=False),
                    axis=alt.Axis(format="$.2f", tickCount=4)),
            color=color, strokeDash=dash, detail="series:N",
            tooltip=[alt.Tooltip("week_date:T", title="Week of", format="%b %d, %Y"),
                     alt.Tooltip("series:N", title="Price"),
                     alt.Tooltip("price_usd_per_gal:Q", title="$ a gallon", format="$.3f")])
        # End labels need 220px on the right. On a narrow screen (a phone) that would
        # crush the plot, so there the margin and the labels go; the phone key below and
        # the tooltips say which line is which.
        wide = "containerSize()[0] >= 600"
        # (Hidden text still counts toward the chart's layout, so it is also cut to 1px.)
        end_labels = alt.Chart(ends).mark_text(align="left", dx=6, fontSize=12, color=ui.INK_2,
                                               opacity=alt.ExprRef(f"{wide} ? 1 : 0"),
                                               limit=alt.ExprRef(f"{wide} ? 0 : 1")).encode(
            x="week_date:T", y="price_usd_per_gal:Q", text="label:N")
        st.altair_chart(alt.layer(lines, end_labels).properties(
            height=300, padding=alt.ExprRef(f"{{'left': 5, 'top': 5, 'bottom': 5, 'right': {wide} ? 220 : 8}}")),
            use_container_width=True)
        st.html('<div class="aa-small aa-phone-only">Dark line: regular. Gray line: premium.'
                + ("" if region == "NUS" else f" Solid: {ui.esc(region_text)}. Dashed: the U.S. average.") + "</div>"
                f'<div class="aa-small">{ui.OBSERVED} · EIA weekly retail prices, to the week of {ui.fmt_date(last_week)}'
                + ("" if region == "NUS" else ". Dashed: the U.S. average") + "</div>")

# --- your shortlist ---------------------------------------------------------------------------
with st.container(key="sectioncard_shortlist"):
    ui.section_card_header("Your shortlist", "playlist_add_check", "shortlist")
    shortlist = [v for v in ss.shortlist if v in labels]
    if not shortlist:
        ui.empty_state("Add cars to your shortlist to see what they cost to fuel.", "Browse cars",
                       "views/explore.py", key="fuel_empty")
        st.stop()

    try:
        trims = queries.trims(tuple(shortlist), region, miles)
    except queries.DatabaseUnavailable:
        ui.empty_state("Can't reach the database right now.")
        st.stop()

    rows, extras = [], []
    for vid in shortlist:
        t = trims[trims.vehicle_id == vid]
        trim_id = ss.get("trims", {}).get(vid)
        if trim_id not in set(t.epa_id):
            from_link = [e for e in t.epa_id if e in ss.get("trim_ids_from_link", set())]
            trim_id = from_link[0] if from_link else None
        now = ui.car_yearly_cost(t, miles, 0.0, trim_id)
        up = ui.car_yearly_cost(t, miles, ui.PRICE_RISE, trim_id)
        if now is not None:
            extras.append(up - now)
        rows.append((labels[vid], "the trim you picked" if trim_id is not None else "average of its trims", now,
                     None if now is None else up - now))

    if extras:
        lo, hi = min(extras), max(extras)
        amount = ui.money(lo) if round(lo) == round(hi) else f"{ui.money(lo)} to {ui.money(hi)}"
        who = "your shortlist costs" if len(extras) > 1 else f"the {rows[0][0]} costs"
        ui.answer(f"If gas goes up ${ui.PRICE_RISE:.2f}, {who} {amount} more a year.")
    else:
        ui.answer("None of these cars has EPA fuel data, so there's no cost estimate.")
    head = "".join(f'<th scope="col">{h}</th>' for h in ["Car", "Based on", "Per year", "Per month",
                                                              f"If gas goes up ${ui.PRICE_RISE:.2f}"])
    body = "".join(
        f"<tr><td><strong>{ui.esc(name)}</strong></td><td class='aa-sub'>{ui.esc(basis)}</td>"
        + ("<td colspan='3' class='aa-muted'>No EPA fuel data</td>" if now is None else
           f"<td class='aa-num'>{ui.money(now)}</td><td class='aa-num'>{ui.money(now / 12)}</td>"
           f"<td class='aa-num'>{ui.money(extra)} more a year</td>") + "</tr>"
        for name, basis, now, extra in rows)
    st.html(f'<div style="overflow-x:auto"><table class="aa-table" style="max-width:860px;min-width:560px"><thead><tr>{head}</tr>'
            f"</thead><tbody>{body}</tbody></table></div>"
            f'<div class="aa-small" style="margin-top:8px">{ui.ESTIMATED} · {ui.esc(region_text)} gas prices, '
            f"{ui.miles_label(miles)} · not a forecast</div>")
    st.page_link("views/compare.py", label="See the 5-year cost race on Compare", icon=":material/arrow_forward:")
