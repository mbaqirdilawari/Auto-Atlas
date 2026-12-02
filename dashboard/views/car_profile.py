"""Car profile: one car in depth (docs/dashboard_design.md, "Car profile" and
"Visual identity", point 6).

Opens from Browse cars (the Profile link) and Compare (the profile button).
Not in the menu; the car is st.session_state.profile, in the link as
?profile=<vehicle_id>. A teal band with the annotated drawing and this car's
numbers replaces the summary strip; the tabs hold the detail.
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
    ui.empty_state("Can't reach the database right now. Check that it is running, then reload the page.")
    st.stop()

labels = {r.vehicle_id: ui.car_name(r.make, r.model, r.model_year) for r in vehicles.itertuples()}
region_names = dict(zip(region_table.region_code, region_table.region_name))


def pick_car():
    ss.profile = ss.profile_picker


vid = ss.get("profile")
if not vid or vid not in labels:
    ui.empty_state("Pick a car to see its profile.")
    _, middle, _ = st.columns([1, 2, 1])
    with middle:
        st.selectbox("Car", list(labels), key="profile_picker", format_func=labels.get, on_change=pick_car,
                     index=None, placeholder="Try: 2021 Toyota RAV4", label_visibility="collapsed")
    st.stop()

region, miles = ss.region, int(ss.miles)
try:
    car = queries.comparison((vid,), region, miles).iloc[0]
    trims = queries.trims((vid,), region, miles)
    dates = queries.data_dates(region)
    recalls = queries.recall_history(vid)
    complaints = queries.complaints(vid)
    summary = queries.complaint_summary(vid)
    tiers = queries.outlook_tiers((vid,))
    notes_band = ui.car_notes(vid, region, miles, with_complaints=True)
except queries.DatabaseUnavailable:
    ui.empty_state("Can't reach the database right now. Nothing is shown, so you don't see old numbers.")
    st.stop()

try:
    notes = queries.score_notes()
    by_make = queries.tier_track_record_by_make()
    record = queries.tier_track_record().set_index("risk_level")
except FileNotFoundError:  # missing, or from another scoring run (queries.check_scoring_run)
    notes = pd.DataFrame(columns=["vehicle_id", "complaints_checked", "make_tier_status", "make_tier_note",
                                  "top_reasons"])
    by_make, record = pd.DataFrame(), None

complaints_checked = queries.complaints_checked(
    [vid], notes, queries.cars_with_complaints() if notes.empty else frozenset())[vid]
cover = queries.recall_coverage()
recalls_not_checked = int(cover["cars_checked"]) < int(cover["cars"])
level = tiers.risk_level.iloc[0] if len(tiers) else None
backtest = record["backtest_years"].iloc[0] if record is not None else "2021-2025"
body, icon = ui.body_type(vehicles.set_index("vehicle_id").at[vid, "vehicle_class"])
reasons = ui.split_reasons(notes.set_index("vehicle_id").at[vid, "top_reasons"]) if vid in set(notes.vehicle_id) else None

# --- the band --------------------------------------------------------------------
with st.container(key="band_profile"):
    left, right = st.columns([5, 6], gap="large", vertical_alignment="center")
    with left:
        st.html(f'<h1 class="aa-band-title" style="margin:0">{ui.esc(labels[vid])}</h1>'
                f'<div class="aa-band-sub">{ui.esc(body)} · {len(trims)} trim{"s" if len(trims) != 1 else ""} in EPA data'
                "</div>")
        in_list = vid in ss.shortlist

        def toggle():
            ss.shortlist, ss._profile_message = ui.toggle_shortlist(ss.shortlist, vid)

        with st.container(horizontal=True, vertical_alignment="center"):
            with st.container(key="mint_profile", width="content"):
                st.button("Remove from compare" if in_list else "Add to compare", type="primary", on_click=toggle,
                          icon=":material/remove:" if in_list else ":material/add:")
            with st.container(key="onwhite_profile", width="content"):
                ui.driving_popover(region_names, key_prefix="profile_pop")
        if ss.get("_profile_message"):
            st.html(f'<div class="aa-band-msg" role="status">{ui.esc(ss.pop("_profile_message"))}</div>')
    with right:
        st.html(ui.annotated_car_html(notes_band, title=f"Drawing of a small SUV, with notes for the {labels[vid]}"))

ui.shortlist_tray(labels)
# 20px + Streamlit's two 14px gaps = 48px between the band and the tabs.
st.html('<div style="height:20px"></div>')

overview, trims_tab, recalls_tab, complaints_tab, outlook_tab = st.tabs(
    ["Overview", "Trims", "Recalls", "Complaints", "Recall outlook"], key="profile_tab", on_change="rerun")
timeline_row = [{"name": labels[vid], "color": ui.SHORTLIST_COLORS[0], "checked": bool(car.recalls_checked),
                 "history": recalls}]

# Fuel cost at today's prices (no gas change: the profile has no gas setting).
yearly = ui.car_yearly_cost(trims, miles, 0.0, None)
per_trim = [c for c in (ui.car_yearly_cost(trims, miles, 0.0, int(e))
                        for e in trims.dropna(subset=["annual_fuel_cost"]).epa_id) if c is not None]
five = None if yearly is None else yearly * ui.YEARS_HEADLINE
status = None
if level in ui.TIERS and len(by_make):
    m = by_make[(by_make.make == car.make) & (by_make.risk_level == level)]
    status = m.make_tier_status.iloc[0] if len(m) else None

# Only the open tab is drawn: charts drawn in a hidden tab come out zero-width.
# The Overview uses Compare's section cards and sentences, in the same order.
if overview.open:
    with overview:
        with st.container(key="sectioncard_pcost"):
            ui.section_card_header("Cost to drive", "local_gas_station", "pcost")
            ui.answer_html(ui.fuel_answer({labels[vid]: five}), "fuel")
            if five is not None:
                spread = (f"{ui.money_range(min(per_trim), max(per_trim))} a year across {len(per_trim)} trims"
                          if len(per_trim) > 1 else f"{ui.money(yearly)} a year")
                st.html(f'<div class="aa-big">{ui.money_10(five)}</div><div class="aa-small">{ui.esc(spread)}</div>')
            st.html(f'<div class="aa-small" style="margin-top:8px">{ui.ESTIMATED} · EIA gas price, week of '
                    f'{ui.fmt_date(dates["prices_to"])} ({ui.esc(ui.region_label(region, region_names))}) · '
                    f"{ui.miles_label(miles)} · average of the car's trims · not a forecast</div>")

        with st.container(key="sectioncard_precalls"):
            ui.section_card_header("Recall history", "build", "precalls")
            ui.answer_html(ui.recall_answer([(labels[vid], car.recall_count, bool(car.recalls_checked))]), "recalls")
            st.altair_chart(ui.recall_timeline_chart(timeline_row, dates["recalls_to"]), use_container_width=True)
            st.html(f'<div class="aa-small">{ui.OBSERVED} · NHTSA recalls to {ui.fmt_date(dates["recalls_to"])}</div>')

        as_of = dates["complaints_to"]
        with st.container(key="sectioncard_pcomplaints"):
            with ui.section_card_header("Owner complaints", "forum", "pcomplaints", "About these numbers"):
                st.write(ui.COMPLAINTS_CAVEAT)
                st.write(ui.TREND_DEFINITION)
            ui.answer_html(ui.complaints_answer([(labels[vid], car.complaints_12m, complaints_checked)]),
                           "complaints")
            if complaints_checked:
                parts = ui.top_parts(complaints, as_of)
                count = 0 if ui.is_missing(car.complaints_12m) else int(car.complaints_12m)
                st.html(f'<div style="font-size:20px;font-weight:600" class="aa-num">{count:,}</div>'
                        '<div class="aa-small">reports in the last 12 months</div>'
                        f'<div style="margin-top:8px">Named most: {ui.esc(parts.part.iloc[0] if len(parts) else "None named")}</div>'
                        f'<div class="aa-small">{ui.esc(ui.trend_text(ui.trend_word(complaints, as_of)))}</div>')
            st.html(f'<div class="aa-small" style="margin-top:8px">{ui.OBSERVED} · NHTSA complaints to '
                    f"{ui.fmt_date(as_of)}</div>")

        with st.container(key="sectioncard_poutlook"):
            with ui.section_card_header("Recall outlook", "insights", "poutlook", "About the Recall outlook"):
                st.write("The outlook compares cars with each other on the same date. It is a model estimate, "
                         "not a safety rating.")
                st.page_link("views/data_methods.py", label="How it works: About the data",
                             icon=":material/arrow_forward:")
            ui.answer_html(ui.outlook_answer([(labels[vid], level, status, ui.make_display_name(car.make))]),
                           "outlook")
            card, _ = st.columns([2, 3])
            with card:
                st.html(ui.outlook_card_html(car.make, level, by_make, backtest, with_note=False))
                if level in ui.TIERS:
                    ui.why_popover(reasons, "the Recalls tab", recalls_not_checked)
                    note = ui.outlook_make_note(car.make, level, by_make)
                    if note:
                        st.html(ui.make_note_html(note))
            st.html(f'<div class="aa-small" style="margin-top:8px">{ui.MODEL} · as of '
                    f'{ui.fmt_date(dates["outlook_as_of"])}</div>')

if trims_tab.open:
    with trims_tab:
        if not len(trims):
            ui.empty_state("EPA has no fuel economy data for this car.")
        else:
            st.html(f'<div class="aa-small" style="margin:8px 0">{ui.OBSERVED} · EPA (trim, MPG, fuel). '
                    f"{ui.ESTIMATED}: fuel cost for {ui.esc(ui.region_label(region, region_names))}, "
                    f"{ui.miles_label(miles)}, gas prices week of {ui.fmt_date(dates['prices_to'])}.</div>")
            table = pd.DataFrame({
                "Trim": trims.variant,
                "Hybrid": trims.powertrain.map(lambda p: "Hybrid" if p == "Hybrid" else ""),
                "Fuel (EPA)": trims.fuel_type.map(lambda f: "Premium fuel (EPA)" if f == "Premium Gasoline"
                                                  else "Regular"),
                "Combined MPG": trims.combined_efficiency.map(lambda v: "No EPA data" if pd.isna(v) else f"{v:g}"),
                "Fuel a year": trims.annual_fuel_cost.map(ui.money),
                f"Fuel over {ui.YEARS_HEADLINE} years": trims.annual_fuel_cost.map(
                    lambda v: ui.money_10(v * ui.YEARS_HEADLINE) if pd.notna(v) else "No estimate"),
                "Note": trims.cost_note.fillna(""),
            })
            st.dataframe(table, hide_index=True, use_container_width=True)

if recalls_tab.open:
    with recalls_tab:
        st.html(f'<div class="aa-small" style="margin:8px 0">{ui.OBSERVED} · NHTSA recalls to '
                f'{ui.fmt_date(dates["recalls_to"])}</div>')
        st.altair_chart(ui.recall_timeline_chart(timeline_row, dates["recalls_to"]), use_container_width=True)
        if not car.recalls_checked:
            ui.empty_state("This car was never looked up in NHTSA's recall data, so we can't say whether it has "
                           "recalls. That is not the same as none.")
        elif not len(recalls):
            ui.empty_state(f"No recalls found in NHTSA data up to {ui.fmt_date(dates['recalls_to'])}.")
        else:
            items = []
            for r in recalls.itertuples():
                parts = "; ".join(sorted({ui.part_name(c) for c in str(r.components).split(";")}))
                notes = [n for n in ("Started by NHTSA's investigators" if r.influenced_by == "ODI" else "",
                                     ui.campaign_size_text(r.campaign_units_affected)) if n]
                items.append(
                    f'<tr><td class="aa-num" style="white-space:nowrap">{ui.fmt_date(r.report_date)}</td>'
                    f"<td><strong>{ui.esc(parts)}</strong>"
                    f'<div class="aa-note">{ui.esc(r.summary or "No summary in NHTSA data.")}</div>'
                    f'<div class="aa-note"><strong>Remedy:</strong> {ui.esc(r.remedy or "Not stated.")}</div></td>'
                    f'<td class="aa-num aa-sub">{ui.esc(r.campaign_number)}'
                    + "".join(f'<div class="aa-note" style="white-space:normal">{ui.esc(n)}</div>' for n in notes)
                    + "</td></tr>")
            # On a phone the table scrolls sideways instead of squeezing the columns together.
            st.html('<div style="overflow-x:auto"><table class="aa-table" style="min-width:700px"><colgroup>'
                    '<col style="width:14%"><col><col style="width:18%"></colgroup>'
                    '<thead><tr><th scope="col">Date</th><th scope="col">Part, summary and remedy</th>'
                    '<th scope="col">Campaign</th></tr></thead><tbody>' + "".join(items) + "</tbody></table></div>")
        st.caption(f"Recalls are free repairs. [Check a VIN at NHTSA]({ui.NHTSA_RECALLS_URL}).")

if complaints_tab.open:
    with complaints_tab:
        as_of = summary.get("complaints_data_as_of") or dates["complaints_to"]
        st.html(f'<div class="aa-small" style="margin:8px 0">{ui.OBSERVED} · NHTSA complaints to '
                f"{ui.fmt_date(as_of)}</div>")
        if not complaints_checked:
            ui.empty_state("This car's complaints were never downloaded from NHTSA, so there is nothing to show. "
                           "That is not the same as none.")
        else:
            recent, before, trend = ui.complaint_trend(complaints, as_of)
            c1, c2, c3, c4 = st.columns(4)
            c1.metric("Last 12 months", f"{int(summary.get('complaints_12m', 0)):,}")
            c2.metric("All time", f"{int(summary.get('complaints_total', 0)):,}")
            c3.metric("Mention a crash", f"{int(summary.get('crash_complaints', 0)):,}")
            c4.metric("Mention a fire", f"{int(summary.get('fire_complaints', 0)):,}")
            ui.answer(trend)
            months = ui.complaint_months(complaints, as_of)
            st.altair_chart(alt.Chart(months).mark_bar(color=ui.ACCENT, cornerRadiusTopLeft=2, cornerRadiusTopRight=2,
                                                       width={"band": 0.7}).encode(
                x=alt.X("yearmonth(month):T", title=None, axis=alt.Axis(format="%b %Y", tickCount=12)),
                y=alt.Y("reports:Q", title=None, axis=alt.Axis(tickMinStep=1, tickCount=4)),
                tooltip=[alt.Tooltip("month:T", title="Month", format="%B %Y"),
                         alt.Tooltip("reports:Q", title="Reports")],
            ).properties(height=200), use_container_width=True)
            parts = ui.top_parts(complaints, as_of)
            if len(parts):
                st.markdown("**Parts named most in the last 12 months**")
                st.dataframe(parts.assign(share=parts.share.map(lambda v: f"{v:.0%} of reports")).rename(
                    columns={"part": "Part", "reports": "Reports", "share": "Share"}), hide_index=True)
        st.caption(ui.COMPLAINTS_CAVEAT)

if outlook_tab.open:
    with outlook_tab:
        st.html(f'<div class="aa-small" style="margin:8px 0">{ui.MODEL} · as of {ui.fmt_date(dates["outlook_as_of"])}'
                "</div>")
        card, _ = st.columns([2, 3])
        with card:
            st.html(ui.outlook_card_html(car.make, level, by_make, backtest))
        if level in ui.TIERS:
            st.markdown("**Why this tier**")
            st.markdown(ui.reasons_markdown(reasons))
            caption = ui.reasons_caption("the Recalls tab", recalls_not_checked) if reasons is not None else None
            if caption:
                st.caption(caption)
        if record is not None and "All cars" in record.index:
            st.caption(ui.all_cars_sentence(record.at["All cars", "tier_recalled_low"],
                                            record.at["All cars", "tier_recalled_high"]))
