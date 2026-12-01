"""Car profile: one car in depth (docs/dashboard_plan.md, "Car profile").

Opens from Explore (the Profile link on every row) or Compare (the button
under each car). Not in the menu. The car is st.session_state.profile,
mirrored in the link as ?profile=<vehicle_id>.
"""

import altair as alt
import pandas as pd
import streamlit as st

from dashboard import components as ui
from dashboard import queries

ss = st.session_state
region, miles = ss.region, int(ss.miles)

try:
    vehicles = queries.vehicles()
except queries.DatabaseUnavailable:
    st.error("Can't reach the database right now.", icon=":material/cloud_off:")
    st.stop()

labels = {r.vehicle_id: ui.car_name(r.make, r.model, r.model_year) for r in vehicles.itertuples()}


def save_profile():
    ss.profile = ss.profile_picker


ss.profile_picker = ss.get("profile")
st.selectbox("Car", list(labels), key="profile_picker", format_func=labels.get, on_change=save_profile,
             index=None, placeholder="Pick a car to see its profile")

vid = ss.get("profile")
if not vid:
    st.info("Pick a car above, or open one from Explore or Compare.", icon=":material/directions_car:")
    st.stop()

try:
    car = queries.comparison((vid,), region, miles).iloc[0]
    trims = queries.trims((vid,), region, miles)
    dates = queries.data_dates(region)
    recalls = queries.recall_history(vid)
    complaints = queries.complaints(vid)
    summary = queries.complaint_summary(vid)
    tiers = queries.outlook_tiers((vid,))
except queries.DatabaseUnavailable:
    st.error("Can't reach the database right now. Nothing below is shown, so you don't see old numbers.",
             icon=":material/cloud_off:")
    st.stop()

try:
    notes = queries.score_notes()
    outlook = queries.outlook_rows(tiers, queries.tier_track_record_by_make(), queries.tier_track_record(),
                                   notes, vehicles).set_index("vehicle_id")
    all_cars = queries.tier_track_record().set_index("risk_level").loc["All cars"]
except (FileNotFoundError, KeyError):
    notes, outlook, all_cars = pd.DataFrame(columns=["vehicle_id", "complaints_checked"]), pd.DataFrame(), None

complaints_checked = queries.complaints_checked([vid], notes)[vid]
vehicle_class = vehicles.set_index("vehicle_id").at[vid, "vehicle_class"]
region_label = "U.S. average" if region == "NUS" else (
    queries.regions().set_index("region_code")["region_name"].get(region, region))

# --- header ------------------------------------------------------------------
region_names = dict(zip(queries.regions().region_code, queries.regions().region_name))
with st.container(horizontal=True, horizontal_alignment="right"):
    ui.driving_popover(region_names)
ui.shortlist_tray(labels)
head_left, head_right = st.columns([4, 1.4], vertical_alignment="bottom")
with head_left:
    label, icon = ui.body_type(vehicle_class)
    st.title(labels[vid])
    st.markdown(f":material/{icon}: {label}")
with head_right:
    in_list = vid in ss.shortlist

    def toggle():
        ss.shortlist, ss._profile_message = ui.toggle_shortlist(ss.shortlist, vid)

    st.button("Remove from shortlist" if in_list else "+ Shortlist", on_click=toggle,
              type="secondary" if in_list else "primary", use_container_width=True)
if ss.get("_profile_message"):
    st.warning(ss.pop("_profile_message"))

# --- summary strip ---------------------------------------------------------------
mpg = trims.dropna(subset=["combined_efficiency"])
if len(mpg):
    low, high = mpg.combined_efficiency.min(), mpg.combined_efficiency.max()
    mpg_text = (f"{low:g}" if low == high else f"{low:g}–{high:g}") + f" {mpg.efficiency_unit.iloc[0]}"
else:
    mpg_text = "Not in EPA data"


def stat(title, value, provenance, sub=""):
    return (f'<div><div class="aa-sub">{ui.esc(title)}</div>'
            f'<div class="aa-headline aa-num" style="font-size:20px">{ui.esc(value)}</div>'
            f'<div>{provenance} <span class="aa-sub">{ui.esc(sub)}</span></div></div>')


st.html(
    '<div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(200px,1fr));gap:24px;'
    f'padding:16px 0;border-top:1px solid {ui.HAIRLINE};border-bottom:1px solid {ui.HAIRLINE}">'
    + stat("Combined MPG", mpg_text, ui.provenance(ui.OBSERVED, "EPA"))
    + stat("Yearly fuel cost", ui.money_range(car.min_annual_fuel_cost, car.max_annual_fuel_cost),
           ui.provenance(ui.ESTIMATED), f"{region_label}, {ui.fmt_miles(miles)}, week of {ui.fmt_date(dates['prices_to'])}")
    + stat("Trims", f"{len(trims)}" if len(trims) else "Not in EPA data", ui.provenance(ui.OBSERVED, "EPA"))
    + "</div>"
)

# Only the open tab is drawn: charts and tables drawn in a hidden tab come out
# zero-width, and it saves the queries for tabs nobody opens.
overview, trims_tab, recalls_tab, complaints_tab, outlook_tab = st.tabs(
    ["Overview", "Trims", "Recalls", "Complaints", "Recall outlook"], key="profile_tab", on_change="rerun")

# --- Overview --------------------------------------------------------------------
level = outlook.at[vid, "risk_level"] if vid in outlook.index else None
has_note = bool(level) and not ui.is_missing(outlook.at[vid, "make_tier_note"])
if overview.open:
    with overview:
        rows = [
            ("Fuel", ui.fuel_text(trims.fuel_type.tolist()), f"{ui.OBSERVED} · EPA"),
            ("Hybrid trims", f"{int((trims.powertrain == 'Hybrid').sum())} of {len(trims)}" if len(trims)
             else "Not in EPA data", f"{ui.OBSERVED} · EPA"),
            ("Recalls", ui.recalls_text(car.recall_count, car.recalls_checked),
             f"{ui.OBSERVED} · NHTSA to {ui.fmt_date(dates['recalls_to'])}"),
            ("Complaints, last 12 months", ui.complaints_text(car.complaints_12m, complaints_checked),
             f"{ui.OBSERVED} · NHTSA to {ui.fmt_date(dates['complaints_to'])}"),
            ("Recall outlook", ui.tier_label(level) + (" (read the make note in Recall outlook)" if has_note else ""),
         f"{ui.MODEL} · as of {ui.fmt_date(dates['outlook_as_of'])}"),
        ]
        st.html(
            '<table class="aa-table" style="max-width:760px"><colgroup><col style="width:34%"><col><col style="width:38%">'
            "</colgroup><tbody>"
            + "".join(f'<tr><td class="aa-row-label">{ui.esc(a)}</td>'
                      f'<td>{ui.provenance(ui.NOT_CHECKED) if b == ui.NOT_CHECKED else ui.esc(b)}</td>'
                      f'<td class="aa-sub">{ui.esc(c)}</td></tr>' for a, b, c in rows)
            + "</tbody></table>"
        )
        st.markdown(f"Check a specific car's open recalls by its VIN: [NHTSA recall lookup]({ui.NHTSA_RECALLS_URL})")

# --- Trims -----------------------------------------------------------------------
if trims_tab.open:
    with trims_tab:
        if not len(trims):
            st.info("EPA has no fuel economy data for this car.", icon=":material/info:")
        else:
            st.caption(f"{ui.OBSERVED} · EPA (trim, MPG, fuel). {ui.ESTIMATED}: fuel costs for {region_label}, "
                       f"{ui.fmt_miles(miles)}, gas prices week of {ui.fmt_date(dates['prices_to'])}.")
            table = pd.DataFrame({
                "Trim": trims.variant,
                "Hybrid": trims.powertrain.map(lambda p: "Hybrid" if p == "Hybrid" else ""),
                "Fuel (EPA)": trims.fuel_type.map(lambda f: "Premium fuel (EPA)" if f == "Premium Gasoline" else "Regular"),
                "Combined MPG": trims.combined_efficiency,
                "Fuel $/yr": trims.annual_fuel_cost,
                f"Fuel $, {ui.YEARS_HEADLINE} years": trims.annual_fuel_cost * ui.YEARS_HEADLINE,
                "Note": trims.cost_note.fillna(""),
            })
            st.dataframe(table, hide_index=True, use_container_width=True, column_config={
                "Fuel $/yr": st.column_config.NumberColumn(format="$%,.0f"),
                f"Fuel $, {ui.YEARS_HEADLINE} years": st.column_config.NumberColumn(format="$%,.0f"),
            })

# --- Recalls ---------------------------------------------------------------------
if recalls_tab.open:
    with recalls_tab:
        st.html(f'<div>{ui.provenance(ui.OBSERVED, "NHTSA")} '
                f'<span class="aa-group-meta">Recalls to {ui.fmt_date(dates["recalls_to"])}</span></div>')
        if not car.recalls_checked:
            st.info("Not checked: this car was never looked up in NHTSA's recall data, so we can't say whether "
                    "it has recalls. That is not the same as none.", icon=":material/help:")
        elif not len(recalls):
            st.write(f"No recalls found in NHTSA data up to {ui.fmt_date(dates['recalls_to'])}.")
        else:
            items = []
            for r in recalls.itertuples():
                parts = "; ".join(sorted({ui.part_name(c) for c in str(r.components).split(";")}))
                started = " · started by NHTSA's investigators" if r.influenced_by == "ODI" else ""
                items.append(
                    f'<tr><td class="aa-num" style="white-space:nowrap">{ui.fmt_date(r.report_date)}</td>'
                    f"<td><strong>{ui.esc(parts)}</strong>"
                    f'<div class="aa-note">{ui.esc(r.summary or "No summary in NHTSA data.")}</div>'
                    f'<div class="aa-note"><strong>Remedy:</strong> {ui.esc(r.remedy or "Not stated.")}</div></td>'
                    f'<td class="aa-num aa-sub">{ui.esc(r.campaign_number)}{ui.esc(started)}</td></tr>')
            st.html('<table class="aa-table"><colgroup><col style="width:14%"><col><col style="width:18%"></colgroup>'
                    '<thead><tr><th scope="col">Date</th><th scope="col">Part, summary and remedy</th>'
                    '<th scope="col">Campaign</th></tr></thead><tbody>' + "".join(items) + "</tbody></table>")
        st.caption(f"Recalls are free repairs. [Check a VIN at NHTSA]({ui.NHTSA_RECALLS_URL}).")

# --- Complaints ----------------------------------------------------------------
if complaints_tab.open:
    with complaints_tab:
        as_of = summary.get("complaints_data_as_of") or dates["complaints_to"]
        st.html(f'<div>{ui.provenance(ui.OBSERVED, "NHTSA")} '
                f'<span class="aa-group-meta">Complaints to {ui.fmt_date(as_of)}</span></div>')
        if not complaints_checked:
            st.info("Not checked: this car's complaints were never downloaded from NHTSA, so there is nothing "
                    "to show. That is not the same as none.", icon=":material/help:")
        else:
            recent, before, trend = ui.complaint_trend(complaints, as_of)
            c1, c2, c3, c4 = st.columns(4)
            c1.metric("Last 12 months", f"{int(summary.get('complaints_12m', 0)):,}")
            c2.metric("All time", f"{int(summary.get('complaints_total', 0)):,}")
            c3.metric("Mention a crash", f"{int(summary.get('crash_complaints', 0)):,}")
            c4.metric("Mention a fire", f"{int(summary.get('fire_complaints', 0)):,}")
            st.write(trend)
            months = ui.complaint_months(complaints, as_of)
            chart = alt.Chart(months).mark_bar(color=ui.ACCENT, cornerRadiusTopLeft=2, cornerRadiusTopRight=2,
                                                width={"band": 0.7}).encode(
                x=alt.X("yearmonth(month):T", title=None, axis=alt.Axis(format="%b %Y", tickCount=12)),
                y=alt.Y("reports:Q", title="Reports", axis=alt.Axis(tickMinStep=1)),
                tooltip=[alt.Tooltip("month:T", title="Month", format="%B %Y"), alt.Tooltip("reports:Q", title="Reports")],
            ).properties(height=220, title=alt.TitleParams("How many owners reported a problem each month?",
                                                            subtitle="Last 36 months of NHTSA data"))
            st.altair_chart(chart, use_container_width=True)
            parts = ui.top_parts(complaints, as_of)
            if len(parts):
                st.markdown("**Parts named most in the last 12 months**")
                st.dataframe(parts.assign(share=parts.share.map(lambda s: f"{s:.0%} of reports")).rename(
                    columns={"part": "Part", "reports": "Reports", "share": "Share"}), hide_index=True)
        st.caption(ui.COMPLAINTS_CAVEAT)

# --- Recall outlook ---------------------------------------------------------------
if outlook_tab.open:
    with outlook_tab:
        st.html(f'<div>{ui.provenance(ui.MODEL)} <span class="aa-group-meta">As of '
                f'{ui.fmt_date(dates["outlook_as_of"])}</span></div>')
        row = outlook.loc[vid].to_dict() | {"make": car.make} if vid in outlook.index else {}
        st.html(f'<div style="font-size:16px;max-width:640px;padding:8px 0">{ui.outlook_cell(row)}</div>')
        if all_cars is not None:
            st.caption(ui.all_cars_sentence(all_cars["tier_recalled_low"], all_cars["tier_recalled_high"]))
        if level:
            st.markdown("**Why this tier**")
            reason_rows = notes[notes.vehicle_id == vid]
            reasons = ui.split_reasons(reason_rows.top_reasons.iloc[0]) if len(reason_rows) else []
            if reasons:
                st.markdown("What pushed this car's outlook up, compared with the average car the model "
                            "learned from:\n" + "\n".join(f"- {r}" for r in reasons))
                st.caption("These come from the Recall outlook's own NHTSA recall data, which covers more cars "
                           "than the Recalls tab, so they can mention recalls that tab shows as Not checked.")
            elif len(reason_rows) and reason_rows.top_reasons.iloc[0] == "":
                st.write("Nothing pushed this car's outlook up: it is at or below the average car on every input.")
            else:
                st.caption("The reasons weren't saved for this scoring run. Run: python -m src.ml.score")
        st.html(f'<div class="aa-footer">{ui.esc(ui.OUTLOOK_FOOTER)} '
                f'<a href="{ui.NHTSA_RECALLS_URL}" target="_blank" rel="noopener">Open the NHTSA VIN lookup</a></div>')
