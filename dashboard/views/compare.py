"""Compare: the shortlisted cars side by side (DESIGN.md; docs/dashboard_design.md, "Compare").

Top: a compact teal band with the title, the driving settings as pills (region,
miles, gas change, and "+ Add a car" while there are fewer than 4 cars) and one
white scoreboard card per car (fuel over 5 years, recalls, Recall outlook).
Below: Cost to drive, Recall history, Owner complaints and Recall outlook, each
in a white card with a mono label, an answer sentence whose key part is in the
accent color, then one picture and one provenance line. Then Export.
No car is called a winner. Data rules: docs/dashboard_plan.md.
"""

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
region, miles, gas = ss.region, int(ss.miles), float(ss.get("gas", 0.0))


def car_tag(vid):
    """The car's name at the top of its column in every section, so a car's
    numbers stay with its name when the columns stack on a phone."""
    return (f'<div class="aa-small" style="font-weight:600;color:{ui.INK};margin-bottom:4px">'
            f'<span class="aa-swatch" style="background:{colors[vid]}"></span>{ui.esc(names[vid])}</div>')


def car_columns(with_spare=False):
    """The same columns in every section, so each car's numbers sit under its card.
    with_spare=True also returns the next empty column (None with 4 cars)."""
    cols = st.columns(n + (1 if n < ui.MAX_SHORTLIST else 0), gap="medium")
    spare = cols[n] if n < ui.MAX_SHORTLIST else None
    return (cols[:n], spare) if with_spare else cols[:n]


# --- the data, once ------------------------------------------------------------------
try:
    trims_all = queries.trims(ids, region, miles)
    cars = queries.comparison(ids, region, miles).set_index("vehicle_id")
    dates = queries.data_dates(region)
    histories = {vid: queries.recall_history(vid) for vid in ids}
    complaints = {vid: queries.complaints(vid) for vid in ids}
    tiers = queries.outlook_tiers(ids)
except queries.DatabaseUnavailable:
    st.error("Can't reach the database right now. Nothing is shown, so you don't see old numbers.",
             icon=":material/cloud_off:")
    st.stop()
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
tier_of = dict(zip(tiers.vehicle_id, tiers.risk_level))
backtest = record["backtest_years"].iloc[0] if record is not None else "2021-2025"


def make_record(vid):
    """(share for the dots, make status) from the make track record, or (None, None)."""
    level = tier_of.get(vid)
    if level not in ui.TIERS or not len(by_make):
        return None, None
    m = by_make[(by_make.make == cars.at[vid, "make"]) & (by_make.risk_level == level)]
    if not len(m):
        return None, None
    status = m.make_tier_status.iloc[0]
    return ui.outlook_share(level, m.make_tier_recalled.iloc[0], m.make_recalled.iloc[0], status), status


# --- trims and fuel cost per car (used by the scoreboard and Cost to drive) ---------------
link_trims = ss.get("trim_ids_from_link", set())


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


trim_options, trim_names, chosen_trim = {}, {}, {}
for vid in ids:
    car_trims = trims_all[trims_all.vehicle_id == vid]
    options = [None] + car_trims.epa_id.astype(int).tolist()
    if vid not in ss.trims:  # first visit: take the trim from a shared link, if any
        from_link = [t for t in options[1:] if t in link_trims]
        ss.trims[vid] = from_link[0] if from_link else None
        link_trims.difference_update(options[1:])
    trim_options[vid] = options
    trim_names[vid] = {int(r.epa_id): trim_label(r) for r in car_trims.itertuples()}
    chosen_trim[vid] = ss.trims[vid] if ss.trims[vid] in options else None

yearly, ranges, counts = {}, {}, {}
for vid in ids:
    t = trims_all[trims_all.vehicle_id == vid]
    trim_id = chosen_trim[vid]
    yearly[vid] = ui.car_yearly_cost(t, miles, gas, trim_id)
    per_trim = [ui.car_yearly_cost(t, miles, gas, int(e)) for e in t.dropna(subset=["annual_fuel_cost"]).epa_id]
    per_trim = [c for c in per_trim if c is not None]
    ranges[vid] = (min(per_trim), max(per_trim)) if per_trim else None
    counts[vid] = (len(per_trim), trim_id is not None)
five = {vid: (None if yearly[vid] is None else yearly[vid] * ui.YEARS_HEADLINE) for vid in ids}


# --- callbacks: settings keep the same session keys and link parameters -----------------
def save_setting(widget, state, link_key, to_link):
    ss[state] = ss[widget]
    st.query_params[link_key] = to_link(ss[widget])


def remember_trim(vid):
    ss.trims[vid] = ss[f"trim_picker__{vid}"]


def remove_car(vid):
    ss.shortlist = [v for v in ss.shortlist if v != vid]
    ss.trims.pop(vid, None)


def add_car(widget="cmp_add"):
    """Add the car picked in the pill's or the dashed card's search."""
    vid = ss.get(widget)
    if vid and vid not in ss.shortlist and len(ss.shortlist) < ui.MAX_SHORTLIST:
        ss.shortlist = list(ss.shortlist) + [vid]
    ss[widget] = None


def add_car_search(widget):
    """The add-a-car search, the same in the pill and in the dashed card."""
    st.selectbox("Add a car", [v for v in labels if v not in ids], index=None, key=widget,
                 format_func=labels.get, on_change=add_car, args=(widget,), placeholder="Search a car")


def open_profile(vid):
    ss.profile = vid


def fuel_price_line(trims, gas_change):
    """'Regular $3.07 → $3.57' for each fuel the shortlisted trims use."""
    priced = trims.dropna(subset=["annual_fuel_cost"]).drop_duplicates("fuel_type")
    parts = []
    for fuel, price in sorted(zip(priced.fuel_type, priced.price_usd_per_gal), key=lambda fp: fp[0] != "Regular Gasoline"):
        word = "Premium" if fuel == "Premium Gasoline" else fuel.split()[0]
        parts.append(f"{word} ${price:.2f}" + (f" → ${price + gas_change:.2f}" if gas_change else ""))
    return " · ".join(parts)


# --- 1. the band: title, setting pills, scoreboard ------------------------------------------
st.html("<style>" + "".join(f".st-key-carcard_{i} {{ border-top-color: {colors[v]} !important; }}"
                            for i, v in enumerate(ids)) + "</style>")
region_text = ui.region_label(region, region_names)
with st.container(key="band_compare"):
    header = st.container(horizontal=True, horizontal_alignment="distribute", vertical_alignment="center")
    with header:
        st.html('<h1 class="aa-band-title" style="margin:0">Compare</h1>', width="content")
    with header, st.container(horizontal=True, horizontal_alignment="right", vertical_alignment="center",
                              key="chips_cmp", width="content"):
        ss.cmp_region, ss.cmp_miles, ss.cmp_gas = region, ui.clamp_miles(miles), ui.parse_gas(gas)
        with st.popover(region_text, help="Where you fill up: gas prices come from EIA for this region"):
            st.selectbox("Region", list(region_names), key="cmp_region",
                         format_func=lambda c: ui.region_label(c, region_names),
                         on_change=save_setting, args=("cmp_region", "region", "region", str))
        with st.popover(ui.miles_label(miles), help="How far you drive"):
            st.select_slider("Miles per year", ui.MILES_OPTIONS, key="cmp_miles", format_func=ui.miles_label,
                             on_change=save_setting, args=("cmp_miles", "miles", "miles", lambda v: str(int(v))),
                             help="15,000 is EPA's assumption")
        with st.popover("Gas: no change" if not gas else f"Gas: {ui.gas_label(gas)}",
                        help="Try a gas price change"):
            st.select_slider("If gas prices change", ui.GAS_OPTIONS, key="cmp_gas", format_func=ui.gas_label,
                             on_change=save_setting, args=("cmp_gas", "gas", "gas", lambda v: f"{v:.2f}"))
            st.caption(fuel_price_line(trims_all, gas))
        if n < ui.MAX_SHORTLIST:
            with st.container(key="mint_cmpadd", width="content"), st.popover("+ Add a car"):
                add_car_search("cmp_add")

    card_cols, spare_col = car_columns(with_spare=True)
    if spare_col is not None:  # the next empty slot: a dashed card that opens the same search
        with spare_col, st.container(key="addcard_cmp", height="stretch"):
            with st.popover("+ Add a car", width="stretch"):
                add_car_search("cmp_add_card")
    for i, (col, vid) in enumerate(zip(card_cols, ids)):
        body, icon = ui.body_type(classes.get(vid))
        n_trims_all = len(trim_names[vid])
        if not n_trims_all:
            trim_text = "No EPA trim data"
        elif chosen_trim[vid] is None:
            trim_text = "All trims (average)" if n_trims_all > 1 else "1 trim"
        else:
            trim_text = trim_names[vid][chosen_trim[vid]]
        share, status = make_record(vid)
        n_priced, picked = counts[vid]
        with col, st.container(key=f"carcard_{i}"):
            st.html(f'<div class="aa-card-name">{ui.esc(names[vid])}</div>'
                    f'<div class="aa-small"><span class="aa-icon" aria-hidden="true" style="font-size:13px;'
                    f'vertical-align:-2px">{icon}</span> {ui.esc(body)}</div>'
                    f'<div class="aa-small" style="margin-top:2px">{ui.esc(trim_text)}</div>'
                    + ui.scoreboard_rows_html(five[vid], yearly[vid], ranges[vid], n_priced, picked,
                                              cars.at[vid, "recall_count"], bool(cars.at[vid, "recalls_checked"]),
                                              tier_of.get(vid), share, status))
            with st.container(horizontal=True, gap="small", vertical_alignment="center"):
                options = trim_options[vid]
                if len(options) > 2:
                    with st.popover("Change trim", type="tertiary"):
                        st.radio(
                            "Trim", options, index=options.index(chosen_trim[vid]), key=f"trim_picker__{vid}",
                            format_func=lambda t, tn=trim_names[vid]: "All trims (average)" if t is None else tn[t],
                            on_change=remember_trim, args=(vid,), label_visibility="collapsed")
                st.space("stretch")
                # Icon buttons: the label is the accessible name, hidden visually (see the CSS).
                if st.button(f"Open the {names[vid]} profile", key=f"profile_btn__{vid}", type="tertiary",
                             icon=":material/open_in_new:", help=f"Open the {names[vid]} profile",
                             on_click=open_profile, args=(vid,)):
                    st.switch_page("views/car_profile.py")
                st.button(f"Remove the {names[vid]} from the comparison", key=f"remove__{vid}", type="tertiary",
                          icon=":material/close:", on_click=remove_car, args=(vid,),
                          help=f"Remove the {names[vid]} from the comparison")


def card_header(label, icon, key, help=None):
    """The mono section label inside a section card, with an (i) popover when
    help is given. Returns the popover (or None)."""
    with st.container(horizontal=True, horizontal_alignment="distribute", vertical_alignment="center",
                      key=f"cardhead_{key}"):
        st.html(f'<div class="aa-card-label"><span class="aa-icon" aria-hidden="true">{icon}</span>'
                f"{ui.esc(label)}</div>")
        return st.popover("", icon=":material/info:", type="tertiary", help=help) if help else None


# --- 2. Cost to drive --------------------------------------------------------------------
with st.container(key="sectioncard_cost"):
    card_header("Cost to drive", "local_gas_station", "cost")
    ui.answer_html(ui.fuel_answer({names[v]: five[v] for v in ids}), "fuel")
    short = ui.short_names([(v, *v.split("|")[:2], v.split("|")[2]) for v in ids])
    chart = ui.cost_race_chart(ids, yearly, names, short, colors, slots, road=True)
    if chart is not None:
        st.altair_chart(chart, use_container_width=True)
    st.html(f'<div class="aa-small">{ui.ESTIMATED} · EIA gas price, week of {ui.fmt_date(dates["prices_to"])} '
            f"({ui.esc(region_text)}): {ui.esc(fuel_price_line(trims_all, gas))} · {ui.miles_label(miles)} · "
            "average of each car's trims unless you pick one · not a forecast</div>")

    with st.expander("Show details"):
        only = st.toggle("Only show differences", value=True, key="cmp_only_diff")
        rows = {"Yearly fuel cost": [ui.money(yearly[v]) if yearly[v] is not None else "No estimate" for v in ids]}
        price_used, mpg, fuel, trims_n, hybrid = [], [], [], [], []
        for vid in ids:
            t = trims_all[trims_all.vehicle_id == vid]
            picked_trim = chosen_trim[vid] if chosen_trim[vid] in set(t.epa_id) else None
            sel = t[t.epa_id == picked_trim] if picked_trim is not None else t
            price_used.append(fuel_price_line(sel, gas) or "No price")
            if picked_trim is not None and pd.notna(sel.combined_efficiency.iloc[0]):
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

# --- 3. Recall history ---------------------------------------------------------------
with st.container(key="sectioncard_recalls"):
    card_header("Recall history", "build", "recalls")
    ui.answer_html(ui.recall_answer([(names[v], cars.at[v, "recall_count"], bool(cars.at[v, "recalls_checked"]))
                                     for v in ids]), "recalls")
    st.altair_chart(ui.recall_timeline_chart(
        [{"name": names[v], "color": colors[v], "checked": bool(cars.at[v, "recalls_checked"]),
          "history": histories[v]} for v in ids], dates["recalls_to"]), use_container_width=True)
    st.html(f'<div class="aa-small">{ui.OBSERVED} · NHTSA recalls to {ui.fmt_date(dates["recalls_to"])}</div>')

# --- 4. Owner complaints -----------------------------------------------------------------
as_of = dates["complaints_to"]
with st.container(key="sectioncard_complaints"):
    with card_header("Owner complaints", "forum", "complaints", "About these numbers"):
        st.write(ui.COMPLAINTS_CAVEAT)
        st.write(ui.TREND_DEFINITION)
    ui.answer_html(ui.complaints_answer([(names[v], cars.at[v, "complaints_12m"], checked[v]) for v in ids]),
                   "complaints")
    for col, vid in zip(car_columns(), ids):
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
                    f'<div class="aa-small">{ui.esc(ui.trend_text(ui.trend_word(c, as_of)))}</div>')
    st.html(f'<div class="aa-small" style="margin-top:8px">{ui.OBSERVED} · NHTSA complaints to {ui.fmt_date(as_of)}</div>')

# --- 5. Recall outlook ------------------------------------------------------------------
note_of = notes.set_index("vehicle_id") if len(notes) else pd.DataFrame()
with st.container(key="sectioncard_outlook"):
    with card_header("Recall outlook", "insights", "outlook", "About the Recall outlook"):
        if record is not None and "All cars" in record.index:
            every = ui.frequency_range(record.at["All cars", "tier_recalled_low"],
                                       record.at["All cars", "tier_recalled_high"])
            st.write(f"Across all cars in {ui.years_label(record.at['All cars', 'backtest_years'])}, "
                     f"{every} model-years got a new recall within 12 months.")
        st.write("The outlook compares cars with each other on the same date. It is a model estimate, "
                 "not a safety rating.")
        st.page_link("views/data_methods.py", label="How it works: About the data", icon=":material/arrow_forward:")
    ui.answer_html(ui.outlook_answer([(names[v], tier_of.get(v), make_record(v)[1],
                                       ui.make_display_name(cars.at[v, "make"])) for v in ids]), "outlook")
    for col, vid in zip(car_columns(), ids):
        with col:
            level = tier_of.get(vid)
            if level not in ui.TIERS:
                st.html(car_tag(vid) + ui.provenance(ui.NOT_CHECKED)
                        + '<div class="aa-small" style="margin-top:4px">This car has no Recall outlook yet.</div>')
                continue
            # "Why?" comes before the make note, so the buttons line up across the cards.
            st.html(car_tag(vid) + ui.outlook_card_html(cars.at[vid, "make"], level, by_make, backtest,
                                                        with_note=False))
            ui.why_popover(ui.split_reasons(note_of.at[vid, "top_reasons"]) if vid in note_of.index else None,
                           "the Recall history above", recalls_not_checked)
            note = ui.outlook_make_note(cars.at[vid, "make"], level, by_make)
            if note:
                st.html(ui.make_note_html(note))
    st.html(f'<div class="aa-small" style="margin-top:8px">{ui.MODEL} · as of {ui.fmt_date(dates["outlook_as_of"])}</div>')

# --- 6. export and share -------------------------------------------------------------------
st.html('<div style="height:20px"></div>')


def shown_trim(v):
    """The trim as the card shows it (its name, not EPA's id)."""
    if chosen_trim[v] is None:
        k = len(trim_names[v])
        return "All trims (average)" if k > 1 else ("1 trim" if k else "No EPA trim data")
    return trim_names[v][chosen_trim[v]]


# The export carries the numbers exactly as the screen shows them: the yearly
# cost in whole dollars and the 5-year total to the nearest $10.
export = pd.DataFrame([{
    "car": names[v], "vehicle_id": v, "trim": shown_trim(v),
    "region": region_text, "miles_per_year": miles,
    "gas_change_per_gallon": gas, "gas_price_week": dates["prices_to"],
    "yearly_fuel_cost_estimated_whole_dollars": None if yearly[v] is None else ui.whole_dollars(yearly[v]),
    f"{ui.YEARS_HEADLINE}_year_fuel_cost_estimated_nearest_10": (
        None if yearly[v] is None else ui.nearest_10(yearly[v] * ui.YEARS_HEADLINE)),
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
