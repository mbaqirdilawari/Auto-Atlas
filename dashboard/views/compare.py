"""Compare: the shortlisted cars side by side (docs/dashboard_plan.md, "Compare").

Cars are columns; rows are grouped into Cost to drive, Efficiency, Recall
history, Owner complaints and Recall outlook. Each group shows its provenance
and date. The headline is the 5-year fuel cost, with differences measured
against the first car in the shortlist. No car is called a winner.
"""

import altair as alt
import pandas as pd
import streamlit as st

from dashboard import components as ui
from dashboard import queries

ss = st.session_state
shortlist = list(ss.shortlist)
region, miles = ss.region, int(ss.miles)

st.title("Compare")

if not shortlist:
    st.info(f"Add up to {ui.MAX_SHORTLIST} cars to compare. Use the Shortlist box above "
            "(for example the 2021 Toyota RAV4 and the 2021 Honda CR-V).",
            icon=":material/playlist_add:")
    st.stop()

ids = tuple(shortlist)
try:
    with st.spinner("Loading the comparison…"):
        cars = queries.comparison(ids, region, miles)
        trims = queries.trims(ids, region, miles)
        tiers = queries.outlook_tiers(ids)
        dates = queries.data_dates(region)
        vehicles = queries.vehicles()
except queries.DatabaseUnavailable:
    st.error("Can't reach the database right now. Nothing below is shown, so you don't see old numbers.",
             icon=":material/cloud_off:")
    st.stop()

try:
    notes = queries.score_notes()
    outlook = queries.outlook_rows(
        tiers, queries.tier_track_record_by_make(), queries.tier_track_record(), notes, vehicles
    ).set_index("vehicle_id")
    all_cars = queries.tier_track_record().set_index("risk_level").loc["All cars"]
except (FileNotFoundError, KeyError):
    notes = pd.DataFrame(columns=["vehicle_id", "complaints_checked"])
    outlook, all_cars = pd.DataFrame(), None

complaints_checked = queries.complaints_checked(ids, notes)
cars = cars.set_index("vehicle_id")
classes = vehicles.set_index("vehicle_id")["vehicle_class"]
region_name = ("U.S. average" if region == "NUS"
               else queries.regions().set_index("region_code")["region_name"].get(region, region))
n = len(shortlist)
names = {vid: ui.car_name(cars.at[vid, "make"], cars.at[vid, "model"], cars.at[vid, "model_year"]) for vid in ids}
colors = dict(zip(ids, ui.SHORTLIST_COLORS))

# --- car identity + trim picker per car --------------------------------------
label_share = 22
widths = [label_share] + [(100 - label_share) / n] * n
link_trims = ss.get("trim_ids_from_link", set())


def trim_label(row):
    # What tells trims apart comes first, so a narrow picker still shows it.
    parts = []
    if pd.notna(row.combined_efficiency):
        parts.append(f"{row.combined_efficiency:g} {row.efficiency_unit}")
    if pd.notna(row.annual_fuel_cost):
        parts.append(f"{ui.money(row.annual_fuel_cost)}/yr")
    if not ui.is_missing(row.powertrain) and row.powertrain:
        parts.append(row.powertrain)
    if row.fuel_type == "Premium Gasoline":
        parts.append("Premium fuel (EPA)")
    parts.append(row.variant)
    return " · ".join(parts)


def remember_trim(vid):
    ss.trims[vid] = ss[f"trim_picker__{vid}"]


cols = st.columns(widths, gap="small")
with cols[0]:
    st.caption("Pick a trim to turn a cost range into one number.")
for col, vid in zip(cols[1:], ids):
    car_trims = trims[trims.vehicle_id == vid]
    options = [None] + car_trims.epa_id.astype(int).tolist()
    if vid not in ss.trims:  # first visit: take the trim from a shared link, if any
        from_link = [t for t in options[1:] if t in link_trims]
        ss.trims[vid] = from_link[0] if from_link else None
        link_trims.difference_update(options[1:])  # matched now; app.py writes it from ss.trims
    chosen = ss.trims[vid] if ss.trims[vid] in options else None
    labels = {int(r.epa_id): trim_label(r) for r in car_trims.itertuples()}
    with col:
        st.markdown(ui.car_identity_markdown(cars.at[vid, "make"], cars.at[vid, "model"],
                                             cars.at[vid, "model_year"], classes.get(vid)))
        st.selectbox(
            "Trim", options, index=options.index(chosen), key=f"trim_picker__{vid}",
            format_func=lambda t, labels=labels, k=len(options) - 1: (
                f"All {k} trims (range)" if t is None else labels[t]),
            on_change=remember_trim, args=(vid,), disabled=len(options) == 1,
            label_visibility="collapsed",
        )
        if st.button("Car profile", key=f"profile_btn__{vid}", icon=":material/arrow_forward:", type="tertiary"):
            ss.profile = vid
            st.switch_page("views/car_profile.py")

# --- per-car numbers ---------------------------------------------------------
per_car = {}
for vid in ids:
    row = cars.loc[vid]
    car_trims = trims[trims.vehicle_id == vid]
    trim_id = ss.trims.get(vid)
    trim = car_trims[car_trims.epa_id == trim_id].iloc[0] if trim_id in set(car_trims.epa_id) else None
    if trim is not None:
        yearly_low = yearly_high = yearly_mid = trim.annual_fuel_cost
        mpg_text = (f"{trim.combined_efficiency:g} {trim.efficiency_unit}"
                    if pd.notna(trim.combined_efficiency) else "Not in EPA data")
        fuel = ui.fuel_text([trim.fuel_type])
        no_cost_note = trim.cost_note
    else:
        yearly_low, yearly_mid, yearly_high = (row.min_annual_fuel_cost, row.avg_annual_fuel_cost,
                                               row.max_annual_fuel_cost)
        if pd.notna(row.best_combined_mpg):
            mpg_text = f"Up to {row.best_combined_mpg:g} MPG"
        elif pd.notna(row.best_combined_mpge):
            mpg_text = f"Up to {row.best_combined_mpge:g} MPGe"
        else:
            mpg_text = "Not in EPA data"
        fuel = ui.fuel_text(car_trims.fuel_type.tolist())
        notes_ = car_trims.cost_note.dropna().unique()
        no_cost_note = notes_[0] if len(notes_) else "no EPA fuel data for this car"
    prices = (car_trims.dropna(subset=["price_usd_per_gal"])
              .drop_duplicates("fuel_type")[["fuel_type", "price_usd_per_gal"]])
    if trim is not None:
        prices = prices[prices.fuel_type == trim.fuel_type]
    per_car[vid] = {
        "trim": trim,
        "low": yearly_low, "mid": yearly_mid, "high": yearly_high,
        "five_year": None if pd.isna(yearly_mid) else ui.YEARS_HEADLINE * yearly_mid,
        "mpg": mpg_text, "fuel": fuel, "no_cost_note": no_cost_note,
        "prices": " · ".join(f"${p:.2f}/gal {f.split()[0].lower()}" for f, p in prices.itertuples(index=False))
                  or "No price",
        "hybrid": "Yes" if trim is not None and trim.powertrain == "Hybrid" else (
            "Some trims" if trim is None and (car_trims.powertrain == "Hybrid").any() else "No"),
    }

reference = ids[0]


def headline(vid):
    c = per_car[vid]
    if pd.isna(c["mid"]):
        return (f'<div class="aa-headline aa-muted">No estimate</div>'
                f'<div class="aa-sub">{ui.esc(c["no_cost_note"].capitalize())}</div>')
    if c["trim"] is not None:
        big = ui.money(c["five_year"])
        basis = "this trim"
    else:
        big = ui.money_range(ui.YEARS_HEADLINE * c["low"], ui.YEARS_HEADLINE * c["high"])
        basis = "trim average"
    if vid == reference:
        diff = "The car the others are measured against"
    else:
        diff = ui.difference_sentence(c["five_year"], per_car[reference]["five_year"], names[reference])
        if c["trim"] is None or per_car[reference]["trim"] is None:
            diff += " (using trim averages)"
    return (f'<div class="aa-headline aa-num">{big}</div>'
            f'<div class="aa-sub">{ui.esc(diff)}</div>'
            + ('<div class="aa-sub">Range across trims. Pick a trim for one number.</div>'
               if basis == "trim average" else ""))


def yearly(vid):
    c = per_car[vid]
    if pd.isna(c["mid"]):
        return '<span class="aa-muted">No estimate</span>'
    if c["trim"] is not None:
        return ui.money(c["mid"])
    return f'{ui.money_range(c["low"], c["high"])}<div class="aa-sub">average {ui.money(c["mid"])}</div>'


def cell(text):
    if text == ui.NOT_CHECKED:
        return ui.provenance(ui.NOT_CHECKED)
    return ui.esc(text)


# --- the comparison table ----------------------------------------------------
def group(title, kind, meta):
    return (f'<tr class="aa-group"><td colspan="{n + 1}"><span class="aa-group-title">{ui.esc(title)}</span> '
            f'{ui.provenance(kind)} <span class="aa-group-meta">{ui.esc(meta)}</span></td></tr>')


def row(label, values, note=None):
    note_html = f'<div class="aa-sub">{ui.esc(note)}</div>' if note else ""
    return (f'<tr><td class="aa-row-label">{ui.esc(label)}{note_html}</td>'
            + "".join(f"<td>{v}</td>" for v in values) + "</tr>")


miles_text = ui.fmt_miles(miles)
price_week = ui.fmt_date(dates["prices_to"])
outlook_as_of = ui.fmt_date(dates["outlook_as_of"])

body = [
    group("Cost to drive", ui.ESTIMATED,
          f"Assumes today's gas price and your miles: {region_name}, week of {price_week}, {miles_text}. "
          "Not a forecast."),
    row(f"{ui.YEARS_HEADLINE}-year fuel cost", [headline(v) for v in ids]),
    row("Yearly fuel cost", [yearly(v) for v in ids]),
    row("Gas price used", [ui.esc(per_car[v]["prices"]) for v in ids], note=f"{ui.OBSERVED} · EIA"),
    group("Efficiency", ui.OBSERVED, "EPA fuel economy, combined city and highway"),
    row("Combined MPG", [ui.esc(per_car[v]["mpg"]) for v in ids]),
    row("Trims (EPA)", [f'{int(cars.at[v, "n_variants"])}' if pd.notna(cars.at[v, "n_variants"])
                        else '<span class="aa-muted">Not in EPA data</span>' for v in ids]),
    row("Hybrid", [per_car[v]["hybrid"] for v in ids]),
    row("Fuel", [ui.esc(per_car[v]["fuel"]) for v in ids],
        note="EPA doesn't say whether premium is required or recommended."),
    group("Recall history", ui.OBSERVED, f"NHTSA recalls to {ui.fmt_date(dates['recalls_to'])}"),
    row("Recalls", [cell(ui.recalls_text(cars.at[v, "recall_count"], cars.at[v, "recalls_checked"]))
                    for v in ids]),
    row("Latest recall", [
        ui.provenance(ui.NOT_CHECKED) if not cars.at[v, "recalls_checked"]
        else (ui.fmt_date(cars.at[v, "latest_recall_date"]) if pd.notna(cars.at[v, "latest_recall_date"])
              else "None found") for v in ids]),
    group("Owner complaints", ui.OBSERVED, f"NHTSA complaints to {ui.fmt_date(dates['complaints_to'])}"),
    row("Complaints, last 12 months",
        [cell(ui.complaints_text(cars.at[v, "complaints_12m"], complaints_checked[v])) for v in ids],
        note=ui.COMPLAINTS_CAVEAT),
    group("Recall outlook", ui.MODEL,
          f"As of {outlook_as_of}. "
          + (ui.all_cars_sentence(all_cars["tier_recalled_low"], all_cars["tier_recalled_high"])
             if all_cars is not None else "")),
    row("Tier and track record",
        [ui.outlook_cell(outlook.loc[v].to_dict() | {"make": cars.at[v, "make"]})
         if v in outlook.index else ui.outlook_cell({}) for v in ids]),
    f'<tr><td colspan="{n + 1}" class="aa-footer">{ui.esc(ui.OUTLOOK_FOOTER)} '
    f'<a href="{ui.NHTSA_RECALLS_URL}" target="_blank" rel="noopener">Open the NHTSA VIN lookup</a></td></tr>',
]

head = "".join(
    f'<th scope="col"><span class="aa-swatch" style="background:{colors[v]}"></span>{ui.esc(names[v])}</th>'
    for v in ids
)
colgroup = "".join(f'<col style="width:{w}%">' for w in widths)
st.html(
    f'<table class="aa-table" aria-label="Comparison of the shortlisted cars"><colgroup>{colgroup}</colgroup>'
    f'<thead><tr><th scope="col"><span class="aa-sub">Car</span></th>{head}</tr></thead>'
    f'<tbody>{"".join(body)}</tbody></table>'
)

# --- chart: yearly fuel cost range per car -----------------------------------
chart_rows = []
for vid in ids:
    c = per_car[vid]
    if pd.isna(cars.at[vid, "avg_annual_fuel_cost"]):
        continue
    chart_rows.append({
        "car": names[vid],
        "lowest": cars.at[vid, "min_annual_fuel_cost"],
        "average": cars.at[vid, "avg_annual_fuel_cost"],
        "highest": cars.at[vid, "max_annual_fuel_cost"],
        "chosen": c["mid"] if c["trim"] is not None else None,
        "lowest_label": ui.money(cars.at[vid, "min_annual_fuel_cost"]),
        "highest_label": ui.money(cars.at[vid, "max_annual_fuel_cost"]),
        "average_label": ui.money(cars.at[vid, "avg_annual_fuel_cost"]),
    })

st.space("medium")
if chart_rows:
    data = pd.DataFrame(chart_rows)
    order = [names[v] for v in ids if names[v] in set(data.car)]
    color = alt.Color("car:N", scale=alt.Scale(domain=order, range=[colors[v] for v in ids if names[v] in order]),
                      legend=alt.Legend(title=None, orient="top", columnPadding=24, labelLimit=0,
                                         symbolType="square"))
    y = alt.Y("car:N", sort=order, title=None, axis=alt.Axis(labelLimit=220, labelFontSize=14, labelColor=ui.INK))
    tooltip = [alt.Tooltip("car:N", title="Car"),
               alt.Tooltip("lowest_label:N", title="Lowest trim"),
               alt.Tooltip("average_label:N", title="Average"),
               alt.Tooltip("highest_label:N", title="Highest trim")]
    span = max(data.highest.max() - data.lowest.min(), 100)
    domain = [data.lowest.min() - 0.18 * span, data.highest.max() + 0.12 * span]  # room for end labels
    base = alt.Chart(data).encode(y=y)
    bar = base.mark_bar(height=10, cornerRadius=4).encode(
        x=alt.X("lowest:Q", title=f"Estimated yearly fuel cost ({region_name}, {miles_text})",
                axis=alt.Axis(format="$,.0f", grid=True, tickCount=6), scale=alt.Scale(domain=domain, nice=False)),
        x2="highest:Q", color=color, tooltip=tooltip)
    avg = base.mark_point(filled=True, size=90, shape="circle", color=ui.INK, stroke=ui.SURFACE,
                          strokeWidth=2).encode(x="average:Q", tooltip=tooltip)
    low_text = base.mark_text(align="right", dx=-8, fontSize=12, color=ui.INK_2).encode(
        x="lowest:Q", text="lowest_label:N")
    high_text = base.mark_text(align="left", dx=8, fontSize=12, color=ui.INK_2).encode(
        x="highest:Q", text="highest_label:N")
    layers = [bar, avg, low_text, high_text]
    if data.chosen.notna().any():
        chosen = alt.Chart(data.dropna(subset=["chosen"])).mark_point(
            shape="diamond", size=140, filled=True, color=ui.ACCENT, stroke=ui.SURFACE, strokeWidth=2
        ).encode(y=y, x="chosen:Q", tooltip=[alt.Tooltip("car:N", title="Car"),
                                              alt.Tooltip("chosen:Q", title="Chosen trim", format="$,.0f")])
        layers.append(chosen)
    chart = alt.layer(*layers).properties(
        title=alt.TitleParams(
            "What could each car cost in fuel per year?",
            subtitle=[f"Bar: lowest to highest trim. Dot: average of the trims"
                      + ("; diamond: the trim you picked." if data.chosen.notna().any() else ".")
                      + f" Estimated from EIA prices, week of {price_week}."]),
        height=alt.Step(48), padding={"left": 8, "right": 48, "top": 8, "bottom": 8},
    )
    st.altair_chart(chart, use_container_width=True)
else:
    st.caption("No fuel cost estimate for these cars, so there is no chart.")

# --- export and share --------------------------------------------------------
export = pd.DataFrame([
    {
        "car": names[v],
        "vehicle_id": v,
        "trim": trim_label(per_car[v]["trim"]) if per_car[v]["trim"] is not None else "All trims",
        "region": region_name,
        "miles_per_year": miles,
        "gas_price_week": dates["prices_to"],
        "yearly_fuel_cost_low_estimated": per_car[v]["low"],
        "yearly_fuel_cost_high_estimated": per_car[v]["high"],
        f"{ui.YEARS_HEADLINE}_year_fuel_cost_estimated": per_car[v]["five_year"],
        "combined_efficiency_epa": per_car[v]["mpg"],
        "fuel_epa": per_car[v]["fuel"],
        "recalls_nhtsa": ui.recalls_text(cars.at[v, "recall_count"], cars.at[v, "recalls_checked"]),
        "recalls_data_to": dates["recalls_to"],
        "complaints_12m_nhtsa": ui.complaints_text(cars.at[v, "complaints_12m"], complaints_checked[v]),
        "complaints_data_to": dates["complaints_to"],
        "recall_outlook_model": ui.tier_label(outlook.loc[v, "risk_level"]).split(" ", 1)[-1]
        if v in outlook.index else ui.NOT_CHECKED,
        "recall_outlook_as_of": dates["outlook_as_of"],
    }
    for v in ids
])
left, right = st.columns([1, 3], vertical_alignment="center")
with left:
    st.download_button("Export to CSV", export.to_csv(index=False), file_name="autoatlas_comparison.csv",
                       mime="text/csv", icon=":material/download:")
with right:
    st.caption("To share this comparison, copy the page address: it keeps the cars, trims, region and miles.")
