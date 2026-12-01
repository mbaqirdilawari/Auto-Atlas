"""Compare: the shortlisted cars side by side (docs/dashboard_design.md, "Compare").

Top to bottom: the car header (sticky), Cost to drive (one fragment, with its
own settings and the cost race), Recall history (timeline), Owner complaints,
Recall outlook (ten dots), and Export. Each section is a label, a plain answer
sentence, one picture and one provenance line. No car is called a winner.
Data rules: docs/dashboard_plan.md.
"""

import json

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
        st.html('<div style="text-align:center;margin-top:48px">'
                '<img src="app/static/autoatlas-mark.svg" alt="" width="56" height="56"></div>'
                '<div class="aa-answer" style="text-align:center">Pick 2 to 4 cars to compare</div>')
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


with st.container(key="compare_cars"):
    car_cols, add_col = car_columns()
    for col, vid in zip(car_cols, ids):
        car_trims = trims_all[trims_all.vehicle_id == vid]
        options = [None] + car_trims.epa_id.astype(int).tolist()
        if vid not in ss.trims:  # first visit: take the trim from a shared link, if any
            from_link = [t for t in options[1:] if t in link_trims]
            ss.trims[vid] = from_link[0] if from_link else None
            link_trims.difference_update(options[1:])
        chosen = ss.trims[vid] if ss.trims[vid] in options else None
        trim_names = {int(r.epa_id): trim_label(r) for r in car_trims.itertuples()}
        body, icon = ui.body_type(classes.get(vid))
        with col:
            st.html(f'<div style="font-size:16px;font-weight:600;line-height:1.3">'
                    f'<span class="aa-swatch" style="background:{colors[vid]}"></span>{ui.esc(names[vid])}</div>')
            st.caption(f":material/{icon}: {body}")
            st.selectbox(
                "Trim", options, index=options.index(chosen), key=f"trim_picker__{vid}",
                format_func=lambda t, tn=trim_names: "All trims (average)" if t is None else tn[t],
                on_change=remember_trim, args=(vid,), disabled=len(options) == 1, label_visibility="collapsed")
            with st.container(horizontal=True, gap="small"):
                if st.button("Profile", key=f"profile_btn__{vid}", type="tertiary", icon=":material/arrow_forward:"):
                    ss.profile = vid
                    st.switch_page("views/car_profile.py")
                st.button("Remove", key=f"remove__{vid}", type="tertiary", icon=":material/close:",
                          on_click=remove_car, args=(vid,), help=f"Remove the {names[vid]}")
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
    ss.cmp_region, ss.cmp_miles, ss.cmp_gas = ss.region, int(ss.miles), float(ss.get("gas", 0.0))
    c_region, c_miles, c_gas = st.columns([1.2, 1.6, 1.6], gap="large")
    with c_region:
        st.selectbox("Region", list(region_names), key="cmp_region",
                     format_func=lambda c: ui.region_label(c, region_names),
                     on_change=save_setting, args=("cmp_region", "region", "region", str),
                     help="Gas prices come from EIA for this region.")
    with c_miles:
        st.slider("Miles per year", 0, ui.MAX_MILES, step=1_000, key="cmp_miles", format="%d",
                  on_change=save_setting, args=("cmp_miles", "miles", "miles", lambda v: str(int(v))),
                  help="15,000 is EPA's assumption")
    with c_gas:
        st.slider("If gas prices change ($ a gallon)", ui.GAS_MIN, ui.GAS_MAX, step=ui.GAS_STEP, key="cmp_gas",
                  format="%+.2f", on_change=save_setting, args=("cmp_gas", "gas", "gas", lambda v: f"{v:.2f}"))
    region, miles, gas = ss.region, int(ss.miles), float(ss.get("gas", 0.0))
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
            f"({ui.esc(region_text)}){f' {gas:+.2f} $/gal' if gas else ''} · {miles:,} miles a year · "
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


def recall_timeline():
    end = pd.Timestamp(dates["recalls_to"])
    first = min([pd.Timestamp(h.report_date.min()) for h in histories.values() if len(h)] or [end])
    start = min(pd.Timestamp("2020-01-01"), pd.Timestamp(first.year, 1, 1))
    dots, lines = [], []
    for row, vid in enumerate(ids):
        checked = bool(cars.at[vid, "recalls_checked"])
        h = histories[vid]
        status = "" if checked and len(h) else ("No recalls found" if checked else ui.NOT_CHECKED)
        lines.append({"row": row, "start": start, "end": end, "dashed": not checked, "status": status,
                      "mid": start + (end - start) / 2})
        if not checked:
            continue
        h = h.assign(month=pd.to_datetime(h.report_date).dt.to_period("M"))
        for _, group in h.groupby("month"):
            k = len(group)
            for i, r in enumerate(group.itertuples()):
                parts = "; ".join(sorted({ui.part_name(c) for c in str(r.components).split(";")}))
                summary = str(r.summary or "No summary in NHTSA data.")
                dots.append({"row": row + (i - (k - 1) / 2) * 0.22, "date": pd.Timestamp(r.report_date),
                             "car": names[vid], "when": ui.fmt_date(r.report_date), "parts": parts,
                             "summary": summary[:160] + ("…" if len(summary) > 160 else ""),
                             "remedy": str(r.remedy or "Not stated.")[:160], "campaign": r.campaign_number})
    lines = pd.DataFrame(lines)
    y_names = json.dumps([names[v] for v in ids])
    y = alt.Y("row:Q", title=None, scale=alt.Scale(domain=[n - 0.5, -0.5], nice=False),
              axis=alt.Axis(values=list(range(n)), labelExpr=f"{y_names}[datum.value]", grid=False, domain=False,
                            ticks=False, labelFontSize=13, labelColor=ui.INK, labelLimit=200))
    x = alt.X("start:T", title=None, scale=alt.Scale(domain=[start.isoformat(), end.isoformat()]),
              axis=alt.Axis(format="%Y", tickCount="year", grid=False))
    solid = alt.Chart(lines[~lines.dashed]).mark_rule(color=ui.HAIRLINE, strokeWidth=1.5).encode(
        x=x, x2="end:T", y=y)
    layers = [solid]
    if lines.dashed.any():
        layers.append(alt.Chart(lines[lines.dashed]).mark_rule(color=ui.MUTED, strokeWidth=1.5,
                                                               strokeDash=[4, 4]).encode(x=x, x2="end:T", y=y))
    status = lines[lines.status != ""]
    if len(status):
        layers.append(alt.Chart(status).mark_text(fontSize=12, color=ui.INK_2, dy=-10).encode(
            x="mid:T", y=y, text="status:N"))
    if dots:
        d = pd.DataFrame(dots)
        layers.append(alt.Chart(d).mark_circle(size=80, opacity=1, stroke="white", strokeWidth=1).encode(
            x="date:T", y=y,
            color=alt.Color("car:N", scale=alt.Scale(domain=[names[v] for v in ids],
                                                     range=[colors[v] for v in ids]), legend=None),
            tooltip=[alt.Tooltip("when:N", title="Date"), alt.Tooltip("parts:N", title="Parts"),
                     alt.Tooltip("summary:N", title="Summary"), alt.Tooltip("remedy:N", title="Remedy"),
                     alt.Tooltip("campaign:N", title="NHTSA campaign")]))
    st.altair_chart(alt.layer(*layers).properties(height=48 * n + 30, padding={"left": 8, "right": 24}),
                    use_container_width=True)


recall_timeline()
st.html(f'<div class="aa-small">{ui.OBSERVED} · NHTSA recalls to {ui.fmt_date(dates["recalls_to"])}</div>')

# --- 4. Owner complaints -----------------------------------------------------------------
try:
    notes = queries.score_notes()
    by_make = queries.tier_track_record_by_make()
    record = queries.tier_track_record().set_index("risk_level")
except FileNotFoundError:
    notes = pd.DataFrame(columns=["vehicle_id", "complaints_checked", "make_tier_status", "make_tier_note",
                                  "top_reasons"])
    by_make, record = pd.DataFrame(), None
checked = queries.complaints_checked(ids, notes)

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
        make = cars.at[vid, "make"]
        m = by_make[(by_make.make == make) & (by_make.risk_level == level)] if len(by_make) else pd.DataFrame()
        status = m.make_tier_status.iloc[0] if len(m) else None
        note = m.make_tier_note.iloc[0] if len(m) and not ui.is_missing(m.make_tier_note.iloc[0]) else None
        share = ui.outlook_share(level, m.make_tier_recalled.iloc[0] if len(m) else None,
                                 m.make_recalled.iloc[0] if len(m) else None, status)
        muted = status == "not_separated"
        word = f"{ui.TIERS[level][1]} outlook"
        card = car_tag(vid)
        if muted and note:
            card += f'<div style="margin-bottom:8px">{ui.esc(note)}</div>'
        card += (f"<div>{ui.ten_dots_html(share, muted=muted)}</div>"
                 f'<div style="font-size:16px;font-weight:600;margin-top:6px;color:{ui.MUTED if muted else ui.INK}">'
                 f"{ui.esc(word)}</div>"
                 f'<div class="aa-small" style="margin-top:4px">'
                 f"{ui.esc(ui.outlook_sentence(make, level, share, status, backtest))}</div>")
        if note and not muted:
            card += f'<div class="aa-small" style="margin-top:6px">{ui.esc(note)}</div>'
        st.html(card)
        reasons = ui.split_reasons(note_of.at[vid, "top_reasons"]) if vid in note_of.index else []
        with st.popover("Why?", type="tertiary"):
            if reasons:
                st.markdown("What pushed this car's outlook up, compared with the average car the model learned "
                            "from:\n" + "\n".join(f"- {r}" for r in reasons))
            else:
                st.write("Nothing pushed this car's outlook up: it is at or below the average car on every input.")
            st.caption("These come from the Recall outlook's own NHTSA recall data, which covers more cars than "
                       "the Recall history above, so they can mention recalls it shows as Not checked.")
st.html(f'<div class="aa-small" style="margin-top:8px">{ui.MODEL} · as of {ui.fmt_date(dates["outlook_as_of"])}</div>')

# --- 6. export and share -------------------------------------------------------------------
st.html('<div style="height:32px"></div>')
yearly_now = {vid: ui.car_yearly_cost(trims_all[trims_all.vehicle_id == vid], int(ss.miles), float(ss.get("gas", 0.0)),
                                      ss.trims.get(vid) if ss.trims.get(vid) in set(trims_all.epa_id) else None)
              for vid in ids}
export = pd.DataFrame([{
    "car": names[v], "vehicle_id": v,
    "trim": "All trims (average)" if ss.trims.get(v) is None else str(ss.trims.get(v)),
    "region": ui.region_label(ss.region, region_names), "miles_per_year": int(ss.miles),
    "gas_change_per_gallon": float(ss.get("gas", 0.0)), "gas_price_week": dates["prices_to"],
    "yearly_fuel_cost_estimated": yearly_now[v],
    f"{ui.YEARS_HEADLINE}_year_fuel_cost_estimated": None if yearly_now[v] is None else yearly_now[v] * ui.YEARS_HEADLINE,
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
