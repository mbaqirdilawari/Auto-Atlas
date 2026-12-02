"""Home: the start page (DESIGN.md; docs/dashboard_design.md, "Home").

1. The teal band: the slogan, the search bar, popular comparisons as short
   chips, and the SUV drawing whose note cards are computed live for the
   featured car (the 2021 Toyota RAV4 until the user picks one).
2. The statement: one sentence about two cars (HOME_PAIR) built from the
   database, then the same cost race as Compare, smaller and without controls,
   with its x axis drawn as a road from Buy to Year 5.
3. Three tiles with real mini visuals: the two cars' recall timeline, the
   RAV4's ten-dot Recall outlook, and this region's regular gas prices.
4. The trust strip: one cell per source with how fresh it is.

Every number comes from the database (or the model files) at runtime.
"""

from urllib.parse import urlencode

import pandas as pd
import streamlit as st

from dashboard import components as ui
from dashboard import queries

ss = st.session_state
region, miles = ss.region, int(ss.miles)

try:
    vehicles = queries.vehicles()
    region_table = queries.regions()
except queries.DatabaseUnavailable:
    ui.empty_state("Can't reach the database right now. Check that it is running, then reload the page.")
    st.stop()

labels = {r.vehicle_id: ui.car_name(r.make, r.model, r.model_year) for r in vehicles.itertuples()}
region_names = dict(zip(region_table.region_code, region_table.region_name))
region_text = ui.region_label(region, region_names)

# --- 1. the band ------------------------------------------------------------------
with st.container(key="band_home"):
    left, right = st.columns([5, 6], gap="large", vertical_alignment="center")
    with left:
        st.html(f'<div class="aa-eyebrow">{ui.esc(ui.home_eyebrow(vehicles))}</div>'
                '<h1 class="aa-slogan">Compare cars on what happens after you buy.</h1>'
                '<div class="aa-lede">Fuel costs where you live, every recall, and a Recall outlook shown with its track record, '
                "from EPA, NHTSA and EIA data.</div>")
        picked = ui.car_search(labels, key="home")
        ui.popular_buttons(labels, key="home")
    with right:
        featured = picked[0] if picked else (ui.FEATURED_CAR if ui.FEATURED_CAR in labels else next(iter(labels)))
        try:
            notes = ui.car_notes(featured, region, miles)
        except queries.DatabaseUnavailable:
            notes = []
        st.html(f'<div class="aa-band-sub" style="text-align:right">{ui.esc(labels[featured])} · '
                f"{ui.esc(ui.driving_label(region_text, miles))}</div>"
                + ui.annotated_car_html(notes, title=f"Drawing of a small SUV, with notes for the {labels[featured]}"))

# --- 2. the statement -------------------------------------------------------------
pair = [v for v in ui.HOME_PAIR if v in labels]
if len(pair) == 2:
    try:
        trims = queries.trims(tuple(pair), region, miles)
        cars = queries.comparison(tuple(pair), region, miles).set_index("vehicle_id")
        histories = {v: queries.recall_history(v) for v in pair}
        dates = queries.data_dates(region)
    except queries.DatabaseUnavailable:
        ui.empty_state("Can't reach the database right now.")
        st.stop()
    info = vehicles.set_index("vehicle_id")
    yearly = {v: ui.car_yearly_cost(trims[trims.vehicle_id == v], miles, 0.0, None) for v in pair}
    bodies = {v: ui.body_type(info.at[v, "vehicle_class"])[0] for v in pair}
    tuples = [(v, info.at[v, "make"], info.at[v, "model"], int(info.at[v, "model_year"])) for v in pair]

    st.html('<div style="height:34px"></div>'  # + Streamlit's 14px gap = 48px
            f'<div class="aa-statement">{ui.home_statement(tuples, yearly, bodies)}</div>'
            '<div style="height:20px"></div>')
    names = {v: labels[v] for v in pair}
    colors = dict(zip(pair, ui.SHORTLIST_COLORS))
    slots = {v: i for i, v in enumerate(pair)}
    short = ui.short_names([(v, *v.split("|")[:2], v.split("|")[2]) for v in pair])
    # The road (Buy, Year 1 ... Year 5) is the chart's own x axis, so the stops line up with the years.
    chart = ui.cost_race_chart(pair, yearly, names, short, colors, slots, height=190, road=True)
    if chart is not None:
        st.altair_chart(chart, use_container_width=True)
    st.html(f'<div class="aa-small">{ui.ESTIMATED} · EIA gas price, week of {ui.fmt_date(dates["prices_to"])} '
            f"({ui.esc(region_text)}) · {ui.miles_label(miles)} · average of each car's trims · not a forecast</div>")
    if st.button("Open this comparison →", key="home_open_pair"):
        ui.start_comparison(pair)

    # --- 3. three tiles -------------------------------------------------------------
    # 20px + the button's and this spacer's 14px Streamlit gaps = 48px
    st.html('<div style="height:20px"></div>')
    t1, t2, t3 = st.columns(3, gap="medium")
    with t1, st.container(key="tile_recalls"):
        st.html('<div class="aa-tile-title">Recall history</div><div class="aa-tile-fact">'
                + ui.esc(ui.recall_answer([(labels[v], cars.at[v, "recall_count"], bool(cars.at[v, "recalls_checked"]))
                                           for v in pair])) + "</div>")
        st.altair_chart(ui.recall_timeline_chart(
            [{"name": ui.display_model(v.split("|")[1]), "color": colors[v],
              "checked": bool(cars.at[v, "recalls_checked"]), "history": histories[v]} for v in pair],
            dates["recalls_to"]), use_container_width=True)
        st.html(f'<div class="aa-small">{ui.OBSERVED} · NHTSA recalls to {ui.fmt_date(dates["recalls_to"])}</div>')

    with t2, st.container(key="tile_outlook"):
        outlook_car = ui.FEATURED_CAR if ui.FEATURED_CAR in labels else pair[0]
        try:
            tiers = queries.outlook_tiers((outlook_car,))
            try:
                by_make = queries.tier_track_record_by_make()
                backtest = queries.tier_track_record()["backtest_years"].iloc[0]
            except FileNotFoundError:  # missing, or from another scoring run
                by_make, backtest = pd.DataFrame(), "2021-2025"
        except queries.DatabaseUnavailable:
            tiers, by_make, backtest = pd.DataFrame(), pd.DataFrame(), "2021-2025"
        level = tiers.risk_level.iloc[0] if len(tiers) else None
        st.html('<div class="aa-tile-title">Recall outlook</div>'
                f'<div class="aa-tile-fact">{ui.esc(labels[outlook_car])}</div>'
                + ui.outlook_card_html(info.at[outlook_car, "make"], level, by_make, backtest)
                + f'<div class="aa-small" style="margin-top:8px">{ui.MODEL} · as of '
                  f'{ui.fmt_date(dates["outlook_as_of"])}</div>')

    with t3, st.container(key="tile_gas"):
        try:
            spark = ui.gas_sparkline(queries.gas_price_history(region), region)
        except queries.DatabaseUnavailable:
            spark = None
        if spark is None:
            st.html('<div class="aa-tile-title">Regular gas</div>'
                    f'<div class="aa-tile-fact">EIA has no gas prices for {ui.esc(region_text)}.</div>')
        else:
            spark_chart, price, week = spark
            st.html('<div class="aa-tile-title">Regular gas</div>'
                    f'<div class="aa-tile-fact">{ui.price_label(price)} · {ui.esc(region_text)}</div>')
            st.altair_chart(spark_chart, use_container_width=True)
            st.html(f'<div class="aa-small">{ui.OBSERVED} · EIA, the last 12 months to the week of '
                    f"{ui.fmt_date(week)}</div>")

# --- 4. the trust strip -----------------------------------------------------------
try:
    dates = queries.data_dates(region)
    cover = queries.recall_coverage()
except queries.DatabaseUnavailable:
    st.stop()
years = vehicles["model_year"]
st.html(ui.trust_strip_html(f"{years.min()}–{years.max()}", int(cover["campaigns"]), dates,
                            len(region_names), urlencode({"region": region, "miles": miles})))
