"""Compare: the shortlisted cars side by side (docs/dashboard_design.md, "Compare").

Top to bottom: the car header (sticky), Cost to drive (one fragment, with its
own settings and the cost race), Recall history (timeline), Owner complaints,
Recall outlook (ten dots), and Export. Each section is a label, a plain answer
sentence, one picture and one provenance line. No car is called a winner.
Data rules: docs/dashboard_plan.md.
"""

import altair as alt
import pandas as pd
import streamlit as st

from dashboard import components as ui
from dashboard import queries

ss = st.session_state

try:
    vehicles = queries.vehicles()
    region_table = queries.regions()
except queries.DatabaseUnavailable:
    st.error("Can't reach the database right now.", icon=":material/cloud_off:")
    st.stop()

labels = {r.vehicle_id: ui.car_name(r.make, r.model, r.model_year) for r in vehicles.itertuples()}
classes = vehicles.set_index("vehicle_id")["vehicle_class"]
region_names = dict(zip(region_table.region_code, region_table.region_name))
shortlist = [v for v in ss.shortlist if v in labels]

# --- empty state -------------------------------------------------------------
if not shortlist:
    _, middle, _ = st.columns([1, 2, 1])
    with middle:
        ui.empty_state("Pick 2 to 4 cars to compare.")
        ui.car_search_and_popular(labels, key="cmp_empty")
    st.stop()

ids = tuple(shortlist)
n = len(ids)
names = {vid: labels[vid] for vid in ids}
colors = dict(zip(ids, ui.SHORTLIST_COLORS))
slots = {vid: i for i, vid in enumerate(ids)}


def car_tag(vid):
    """The car's name at the top of its column in every section. Streamlit can't
    keep the header stuck on screen (every element sits in its own wrapper div),
    so each section repeats the names, as the design's fallback says. Inside the
    column, the name stays with its numbers when columns stack on a phone."""
    return (f'<div class="aa-small" style="font-weight:600;color:{ui.INK};margin-bottom:4px">'
            f'<span class="aa-swatch" style="background:{colors[vid]}"></span>{ui.esc(names[vid])}</div>')


def car_columns():
    """The same columns in every section, so each car's numbers sit under its name."""
    cols = st.columns(n + (1 if n < ui.MAX_SHORTLIST else 0), gap="medium")
    return cols[:n], (cols[n] if n < ui.MAX_SHORTLIST else None)


try:
    trims_all = queries.trims(ids, ss.region, int(ss.miles))
except queries.DatabaseUnavailable:
    st.error("Can't reach the database right now. Nothing below is shown, so you don't see old numbers.",
             icon=":material/cloud_off:")
    st.stop()

# --- 1. car header (sticky) ---------------------------------------------------------
link_trims = ss.get("trim_ids_from_link", set())


def remember_trim(vid):
    ss.trims[vid] = ss[f"trim_picker__{vid}"]


def remove_car(vid):
    ss.shortlist = [v for v in ss.shortlist if v != vid]
    ss.trims.pop(vid, None)


def add_car():
    vid = ss.get("cmp_add")
    if vid and vid not in ss.shortlist and len(ss.shortlist) < ui.MAX_SHORTLIST:
        ss.shortlist = list(ss.shortlist) + [vid]
    ss.cmp_add = None


def trim_label(row):
    parts = []
    if pd.notna(row.combined_efficiency):
        parts.append(f"{row.combined_efficiency:g} {row.efficiency_unit}")
    if not ui.is_missing(row.powertrain) and row.powertrain:
        parts.append(row.powertrain)
    if row.fuel_type == "Premium Gasoline":
        parts.append("Premium fuel (EPA)")
    parts.append(row.variant)
    return " · ".join(parts)


def open_profile(vid):
    ss.profile = vid


# Each card's top bar takes its car's shortlist color.
st.html("<style>" + "".join(f".st-key-carcard_{i} {{ border-top-color: {colors[v]} !important; }}"
                            for i, v in enumerate(ids)) + "</style>")
with st.container(key="compare_cars"):
    car_cols, add_col = car_columns()
    for i, (col, vid) in enumerate(zip(car_cols, ids)):
        car_trims = trims_all[trims_all.vehicle_id == vid]
        options = [None] + car_trims.epa_id.astype(int).tolist()
        if vid not in ss.trims:  # first visit: take the trim from a shared link, if any
            from_link = [t for t in options[1:] if t in link_trims]
            ss.trims[vid] = from_link[0] if from_link else None
            link_trims.difference_update(options[1:])
        chosen = ss.trims[vid] if ss.trims[vid] in options else None
        trim_names = {int(r.epa_id): trim_label(r) for r in car_trims.itertuples()}
        body, icon = ui.body_type(classes.get(vid))
        if not len(car_trims):
            trim_text = "No EPA trim data"
        elif chosen is None:
            trim_text = "All trims (average)" if len(car_trims) > 1 else "1 trim"
        else:
            trim_text = trim_names[chosen]
        with col, st.container(key=f"carcard_{i}"):
            st.html(f'<div class="aa-card-name">{ui.esc(names[vid])}</div>'
                    f'<div class="aa-small"><span class="aa-icon" aria-hidden="true" style="font-size:13px;vertical-align:-2px">{icon}'
                    f"</span> {ui.esc(body)}</div>"
                    f'<div class="aa-small" style="margin-top:2px">{ui.esc(trim_text)}</div>')
            with st.container(horizontal=True, gap="small", vertical_alignment="center"):
                if len(options) > 2:
                    with st.popover("Change trim", type="tertiary"):
                        st.radio(
                            "Trim", options, index=options.index(chosen), key=f"trim_picker__{vid}",
                            format_func=lambda t, tn=trim_names: "All trims (average)" if t is None else tn[t],
                            on_change=remember_trim, args=(vid,), label_visibility="collapsed")
                st.space("stretch")
                # Icon buttons: the label is the accessible name, hidden visually (see .aa-icon-btn CSS).
                if st.button(f"Open the {names[vid]} profile", key=f"profile_btn__{vid}", type="tertiary",
                             icon=":material/open_in_new:", help=f"Open the {names[vid]} profile",
                             on_click=open_profile, args=(vid,)):
                    st.switch_page("views/car_profile.py")
                st.button(f"Remove the {names[vid]} from the comparison", key=f"remove__{vid}", type="tertiary",
                          icon=":material/close:", on_click=remove_car, args=(vid,),
                          help=f"Remove the {names[vid]} from the comparison")
    if add_col is not None:
        with add_col:
            st.selectbox("Add a car", [v for v in labels if v not in ids], index=None, key="cmp_add",
                         format_func=labels.get, on_change=add_car,
                         placeholder="Add another car to compare" if n == 1 else "Add a car")


# --- 2. Cost to drive (one fragment: moving a slider redraws only this) ----------------
def save_setting(widget, state, link_key, to_link):
    ss[state] = ss[widget]
    st.query_params[link_key] = to_link(ss[widget])


def fuel_price_line(trims, gas):
    """'Regular $3.07 → $3.57' for each fuel the shortlisted trims use."""
    priced = trims.dropna(subset=["annual_fuel_cost"]).drop_duplicates("fuel_type")
    parts = []
    for fuel, price in sorted(zip(priced.fuel_type, priced.price_usd_per_gal), key=lambda fp: fp[0] != "Regular Gasoline"):
        word = "Premium" if fuel == "Premium Gasoline" else fuel.split()[0]
        parts.append(f"{word} ${price:.2f}" + (f" → ${price + gas:.2f}" if gas else ""))
    return " · ".join(parts)


@st.fragment
def cost_section():
    ui.section("Cost to drive", "local_gas_station")
    ss.cmp_region, ss.cmp_miles = ss.region, ui.clamp_miles(ss.miles)
    ss.cmp_gas = ui.parse_gas(ss.get("gas", 0.0))
    c_region, c_miles, c_gas = st.columns([1.2, 1.6, 1.6], gap="large")
    with c_region:
        st.selectbox("Region", list(region_names), key="cmp_region",
                     format_func=lambda c: ui.region_label(c, region_names),
                     on_change=save_setting, args=("cmp_region", "region", "region", str),
                     help="Gas prices come from EIA for this region.")
    with c_miles:
        st.select_slider("Miles per year", ui.MILES_OPTIONS, key="cmp_miles", format_func=ui.miles_label,
                         on_change=save_setting, args=("cmp_miles", "miles", "miles", lambda v: str(int(v))),
                         help="15,000 is EPA's assumption")
    with c_gas:
        st.select_slider("If gas prices change", ui.GAS_OPTIONS, key="cmp_gas", format_func=ui.gas_label,
                         on_change=save_setting, args=("cmp_gas", "gas", "gas", lambda v: f"{v:.2f}"))
    region, miles, gas = ss.region, int(ss.miles), float(ss.get("gas", 0.0))
    if not queries.database_reachable():  # the fragment reruns without app.py's check
        st.error("Can't reach the database right now.", icon=":material/cloud_off:")
        return
    try:
        trims = queries.trims(ids, region, miles)
        dates = queries.data_dates(region)
    except queries.DatabaseUnavailable:
        st.error("Can't reach the database right now.", icon=":material/cloud_off:")
        return
    with c_gas:
        st.html(f'<div class="aa-small">{ui.esc(fuel_price_line(trims, gas))}</div>')

    yearly, ranges, counts = {}, {}, {}
    for vid in ids:
        t = trims[trims.vehicle_id == vid]
        trim_id = ss.trims.get(vid) if ss.trims.get(vid) in set(t.epa_id) else None
        yearly[vid] = ui.car_yearly_cost(t, miles, gas, trim_id)
        per_trim = [ui.car_yearly_cost(t, miles, gas, int(e)) for e in t.dropna(subset=["annual_fuel_cost"]).epa_id]
        per_trim = [c for c in per_trim if c is not None]
        ranges[vid] = (min(per_trim), max(per_trim)) if per_trim else None
        counts[vid] = (len(per_trim), trim_id is not None)
    five = {vid: (None if yearly[vid] is None else yearly[vid] * ui.YEARS_HEADLINE) for vid in ids}

    ui.answer(ui.fuel_answer({names[v]: five[v] for v in ids}))

    car_cols, _ = car_columns()
    for col, vid in zip(car_cols, ids):
        with col:
            if five[vid] is None:
                st.html(car_tag(vid) + '<div class="aa-big aa-muted">No estimate</div>'
                        '<div class="aa-small">No EPA fuel data for this car</div>')
                continue
            n_trims, picked = counts[vid]
            extra = ""
            if not picked and n_trims > 1:
                extra = (f'<div class="aa-small">average of {n_trims} trims · '
                         f"{ui.money_range(*ranges[vid])} a year across trims</div>")
            st.html(car_tag(vid) + f'<div class="aa-big">{ui.money_10(five[vid])}</div>'
                    f'<div class="aa-small">{ui.money(yearly[vid])} a year</div>{extra}')

    cost_race_chart(yearly)
    region_text = ui.region_label(region, region_names)
    st.html(f'<div class="aa-small">{ui.ESTIMATED} · EIA gas price, week of {ui.fmt_date(dates["prices_to"])} '
            f"({ui.esc(region_text)}){f', {ui.gas_label(gas)}' if gas else ''} · {ui.miles_label(miles)} · "
            "average of each car's trims unless you pick one · not a forecast</div>")
    details(trims, yearly, miles, gas)


def cost_race_chart(yearly):
    known = [vid for vid in ids if yearly[vid] is not None]
    if not known:
        return
    short = ui.short_names([(v, *v.split("|")[:2], v.split("|")[2]) for v in ids])
    race = ui.cost_race({vid: yearly[vid] for vid in known})
    race["name"] = race.car.map(names)
    race["slot"] = race.car.map(slots)
    race["label"] = race.total.map(lambda t: ui.money_10(t))
    height = 280
    top = race.total.max() * 1.12
    # End labels at least 14px apart: convert 14px to dollars on this y scale.
    ends = race[race.year == ui.YEARS_HEADLINE].copy()
    ends["label_y"] = ui.spread_labels(list(ends.total), 14 * top / height)
    ends["end_label"] = ends.car.map(short) + " " + ends.label
    domain = [names[v] for v in known]
    color = alt.Color("name:N", scale=alt.Scale(domain=domain, range=[colors[v] for v in known]), legend=None)
    dash = alt.StrokeDash("name:N", scale=alt.Scale(
        domain=domain, range=[[1, 0] if slots[v] % 2 == 0 else [6, 4] for v in known]), legend=None)
    x = alt.X("year:Q", title=None, scale=alt.Scale(domain=[0, ui.YEARS_HEADLINE], nice=False),
              axis=alt.Axis(values=list(range(ui.YEARS_HEADLINE + 1)), grid=False,
                            labelOverlap=False,
                            # On a narrow chart (a phone) only Today and Year 5 are labelled,
                            # so the labels never collide and Year 5 is never dropped.
                            labelExpr="datum.value == 0 ? 'Today' : (width < 300 && datum.value < "
                                      f"{ui.YEARS_HEADLINE} ? '' : 'Year ' + datum.value)"))
    y = alt.Y("total:Q", title=None, scale=alt.Scale(domain=[0, top], nice=False),
              axis=alt.Axis(format="$,.0f", tickCount=4, domain=False, ticks=False))
    lines = alt.Chart(race).mark_line(strokeWidth=2).encode(x=x, y=y, color=color, strokeDash=dash,
                                                             detail="name:N")
    labels_layer = alt.Chart(ends).mark_text(align="left", dx=10, fontSize=12, color=ui.INK).encode(
        x=x, y=alt.Y("label_y:Q"), text="end_label:N")
    end_dots = alt.Chart(ends).mark_circle(size=40).encode(x=x, y="total:Q", color=color)
    # Hover: a vertical rule and every car's total at that year.
    wide = race.pivot_table(index="year", columns="car", values="total").reset_index()
    tips = [alt.Tooltip("year_label:N", title="When")]
    for i, vid in enumerate(known):
        wide[f"c{i}"] = wide[vid].map(ui.money_10)
        tips.append(alt.Tooltip(f"c{i}:N", title=names[vid]))
    wide["year_label"] = wide.year.map(lambda yv: "Today" if yv == 0 else f"After {yv} year{'s' if yv > 1 else ''}")
    hover = alt.selection_point(fields=["year"], nearest=True, on="pointerover", empty=False, clear="pointerout")
    rule = alt.Chart(wide).mark_rule(color=ui.MUTED, strokeWidth=1).encode(
        x=x, opacity=alt.condition(hover, alt.value(1), alt.value(0)), tooltip=tips).add_params(hover)
    layers = [rule, lines, end_dots, labels_layer]
    totals = ends.total
    if len(known) >= 2 and totals.max() - totals.min() >= 100:
        lo, hi = totals.min(), totals.max()
        bracket = pd.DataFrame({"year": [ui.YEARS_HEADLINE], "lo": [lo], "hi": [hi], "mid": [(lo + hi) / 2],
                                "text": [f"about ${ui.round_to_100(hi - lo):,}"]})
        layers.append(alt.Chart(bracket).mark_rule(color=ui.INK, strokeWidth=1, xOffset=-14).encode(
            x=x, y="lo:Q", y2="hi:Q"))
        # A halo (the same text with a thick surface-colored outline, drawn first)
        # keeps the gap label readable where it crosses another car's line.
        for halo in (True, False):
            style = {"stroke": ui.SURFACE, "strokeWidth": 5, "strokeJoin": "round"} if halo else {}
            layers.append(alt.Chart(bracket).mark_text(align="right", dx=-20, fontSize=12, fontWeight=600,
                                                       color=ui.INK, **style).encode(x=x, y="mid:Q",
                                                                                     text="text:N"))
    chart = alt.layer(*layers).properties(height=height, padding={"left": 8, "right": 112, "top": 12, "bottom": 4})
    st.altair_chart(chart, use_container_width=True)


def details(trims, yearly, miles, gas):
    with st.expander("Show details"):
        only = st.toggle("Only show differences", value=True, key="cmp_only_diff")
        cars = queries.comparison(ids, ss.region, miles).set_index("vehicle_id")
        rows = {}
        rows["Yearly fuel cost"] = [ui.money(yearly[v]) if yearly[v] is not None else "No estimate" for v in ids]
        price_used, mpg, fuel, trims_n, hybrid = [], [], [], [], []
        for vid in ids:
            t = trims[trims.vehicle_id == vid]
            picked = ss.trims.get(vid) if ss.trims.get(vid) in set(t.epa_id) else None
            sel = t[t.epa_id == picked] if picked is not None else t
            price_used.append(fuel_price_line(sel, gas) or "No price")
            if picked is not None and pd.notna(sel.combined_efficiency.iloc[0]):
                mpg.append(f"{sel.combined_efficiency.iloc[0]:g} {sel.efficiency_unit.iloc[0]}")
            elif pd.notna(cars.at[vid, "best_combined_mpg"]):
                mpg.append(f"Up to {cars.at[vid, 'best_combined_mpg']:g} MPG")
            else:
                mpg.append("Not in EPA data")
            fuel.append(ui.fuel_text(sel.fuel_type.tolist()))
            trims_n.append(f"{len(t)}" if len(t) else "Not in EPA data")
            hybrid.append("Yes" if (sel.powertrain == "Hybrid").all() and len(sel) else
                          ("Some trims" if (sel.powertrain == "Hybrid").any() else "No"))
        rows.update({"Gas price used": price_used, "Combined MPG": mpg, "Fuel type": fuel, "Trims": trims_n,
                     "Hybrid": hybrid})
        shown, hidden = ui.differing_rows(rows) if only else (rows, 0)
        if shown:
            head = "".join(f'<th scope="col">{ui.esc(names[v])}</th>' for v in ids)
            body = "".join(f'<tr><td class="aa-row-label">{ui.esc(k)}</td>'
                           + "".join(f"<td>{ui.esc(x)}</td>" for x in vals) + "</tr>"
                           for k, vals in shown.items())
            st.html(f'<table class="aa-table"><thead><tr><th></th>{head}</tr></thead><tbody>{body}</tbody></table>')
        else:
            st.write("Every row is the same for these cars.")
        if hidden:
            st.caption(ui.hidden_rows_line(hidden))
        st.caption("Premium fuel is shown as EPA lists it. EPA doesn't say whether it is required or recommended.")


cost_section()

# --- 3. Recall history ---------------------------------------------------------------
try:
    cars = queries.comparison(ids, ss.region, int(ss.miles)).set_index("vehicle_id")
    dates = queries.data_dates(ss.region)
    histories = {vid: queries.recall_history(vid) for vid in ids}
    complaints = {vid: queries.complaints(vid) for vid in ids}
    tiers = queries.outlook_tiers(ids)
except queries.DatabaseUnavailable:
    st.error("Can't reach the database right now. Nothing below is shown, so you don't see old numbers.",
             icon=":material/cloud_off:")
    st.stop()

ui.section("Recall history", "build")
ui.answer(ui.recall_answer([(names[v], cars.at[v, "recall_count"], bool(cars.at[v, "recalls_checked"]))
                            for v in ids]))


st.altair_chart(ui.recall_timeline_chart(
    [{"name": names[v], "color": colors[v], "checked": bool(cars.at[v, "recalls_checked"]), "history": histories[v]}
     for v in ids], dates["recalls_to"]), use_container_width=True)
st.html(f'<div class="aa-small">{ui.OBSERVED} · NHTSA recalls to {ui.fmt_date(dates["recalls_to"])}</div>')

# --- 4. Owner complaints -----------------------------------------------------------------
try:
    notes = queries.score_notes()
    by_make = queries.tier_track_record_by_make()
    record = queries.tier_track_record().set_index("risk_level")
except FileNotFoundError:  # missing, or from another scoring run (queries.check_scoring_run)
    notes = pd.DataFrame(columns=["vehicle_id", "complaints_checked", "make_tier_status", "make_tier_note",
                                  "top_reasons"])
    by_make, record = pd.DataFrame(), None
checked = queries.complaints_checked(ids, notes, queries.cars_with_complaints() if notes.empty else frozenset())
cover = queries.recall_coverage()
recalls_not_checked = int(cover["cars_checked"]) < int(cover["cars"])

with ui.section_with_info("Owner complaints", "forum", "complaints", "About these numbers"):
    st.write(ui.COMPLAINTS_CAVEAT)
as_of = dates["complaints_to"]
car_cols, _ = car_columns()
for col, vid in zip(car_cols, ids):
    with col:
        if not checked[vid]:
            st.html(car_tag(vid) + ui.provenance(ui.NOT_CHECKED)
                    + '<div class="aa-small" style="margin-top:4px">Complaints weren\'t downloaded for this car.</div>')
            continue
        c = complaints[vid]
        parts = ui.top_parts(c, as_of)
        top = parts.part.iloc[0] if len(parts) else "None named"
        raw = cars.at[vid, "complaints_12m"]
        count = 0 if ui.is_missing(raw) else int(raw)
        st.html(car_tag(vid) + f'<div style="font-size:20px;font-weight:600" class="aa-num">{count:,}</div>'
                f'<div class="aa-small">reports in the last 12 months</div>'
                f'<div style="margin-top:8px">Named most: {ui.esc(top)}</div>'
                f'<div class="aa-small">Trend: {ui.trend_word(c, as_of)} (last 6 months against the 6 before)</div>')
st.html(f'<div class="aa-small" style="margin-top:8px">{ui.OBSERVED} · NHTSA complaints to {ui.fmt_date(as_of)}</div>')

# --- 5. Recall outlook ------------------------------------------------------------------
with ui.section_with_info("Recall outlook", "insights", "outlook", "About the Recall outlook"):
    if record is not None and "All cars" in record.index:
        every = ui.frequency_range(record.at["All cars", "tier_recalled_low"], record.at["All cars", "tier_recalled_high"])
        st.write(f"Across all cars in {ui.years_label(record.at['All cars', 'backtest_years'])}, "
                 f"{every} model-years got a new recall within 12 months.")
    st.write("The outlook compares cars with each other on the same date. It is a model estimate, "
             "not a safety rating.")
    st.page_link("views/data_methods.py", label="How it works: About the data", icon=":material/arrow_forward:")

tier_of = dict(zip(tiers.vehicle_id, tiers.risk_level))
note_of = notes.set_index("vehicle_id") if len(notes) else pd.DataFrame()
backtest = record["backtest_years"].iloc[0] if record is not None else "2021-2025"
car_cols, _ = car_columns()
for col, vid in zip(car_cols, ids):
    with col:
        level = tier_of.get(vid)
        if level not in ui.TIERS:
            st.html(car_tag(vid) + ui.provenance(ui.NOT_CHECKED)
                    + '<div class="aa-small" style="margin-top:4px">This car has no Recall outlook yet.</div>')
            continue
        st.html(car_tag(vid) + ui.outlook_card_html(cars.at[vid, "make"], level, by_make, backtest))
        ui.why_popover(ui.split_reasons(note_of.at[vid, "top_reasons"]) if vid in note_of.index else None,
                       "the Recall history above", recalls_not_checked)
st.html(f'<div class="aa-small" style="margin-top:8px">{ui.MODEL} · as of {ui.fmt_date(dates["outlook_as_of"])}</div>')

# --- 6. export and share -------------------------------------------------------------------
st.html('<div style="height:32px"></div>')
yearly_now = {vid: ui.car_yearly_cost(trims_all[trims_all.vehicle_id == vid], int(ss.miles), float(ss.get("gas", 0.0)),
                                      ss.trims.get(vid) if ss.trims.get(vid) in set(trims_all.epa_id) else None)
              for vid in ids}
def shown_trim(v):
    """The trim as the card shows it (its name, not EPA's id)."""
    t = trims_all[trims_all.vehicle_id == v]
    picked = ss.trims.get(v) if ss.trims.get(v) in set(t.epa_id) else None
    if picked is None:
        return "All trims (average)" if len(t) > 1 else ("1 trim" if len(t) else "No EPA trim data")
    return trim_label(t[t.epa_id == picked].iloc[0])


# The export carries the numbers exactly as the screen shows them: the yearly
# cost in whole dollars and the 5-year total to the nearest $10.
export = pd.DataFrame([{
    "car": names[v], "vehicle_id": v, "trim": shown_trim(v),
    "region": ui.region_label(ss.region, region_names), "miles_per_year": int(ss.miles),
    "gas_change_per_gallon": float(ss.get("gas", 0.0)), "gas_price_week": dates["prices_to"],
    "yearly_fuel_cost_estimated_whole_dollars": None if yearly_now[v] is None else ui.whole_dollars(yearly_now[v]),
    f"{ui.YEARS_HEADLINE}_year_fuel_cost_estimated_nearest_10": (
        None if yearly_now[v] is None else ui.nearest_10(yearly_now[v] * ui.YEARS_HEADLINE)),
    "recalls_nhtsa": ui.recalls_text(cars.at[v, "recall_count"], cars.at[v, "recalls_checked"]),
    "recalls_data_to": dates["recalls_to"],
    "complaints_12m_nhtsa": ui.complaints_text(cars.at[v, "complaints_12m"], checked[v]),
    "complaints_data_to": dates["complaints_to"],
    "recall_outlook_model": ui.TIERS[tier_of[v]][1] if tier_of.get(v) in ui.TIERS else ui.NOT_CHECKED,
    "recall_outlook_as_of": dates["outlook_as_of"],
} for v in ids])
left, right = st.columns([1, 3], vertical_alignment="center")
with left:
    st.download_button("Export to CSV", export.to_csv(index=False), file_name="autoatlas_comparison.csv",
                       mime="text/csv", icon=":material/download:")
with right:
    st.caption("To share this comparison, copy the page address: it keeps the cars, trims, region, miles and "
               "gas change.")
