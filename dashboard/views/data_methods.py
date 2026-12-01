"""Data and methods (docs/dashboard_plan.md, "Data and methods").

For graders and the team: how fresh each source is, whether the last pipeline
runs worked, how much of the data is covered, and what the Recall outlook
model can and can't do. Green, amber and red appear only here, for system
status, and always with an icon and a word.
"""

import pandas as pd
import streamlit as st

from dashboard import components as ui
from dashboard import queries

DOCS = queries.ROOT / "docs"

st.title("About the data")

try:
    runs = queries.pipeline_runs()
    cover = queries.coverage()
    dates = queries.data_dates("NUS")
    vehicles = queries.vehicles()
except queries.DatabaseUnavailable:
    st.error("Can't reach the database right now, so data freshness can't be shown.", icon=":material/cloud_off:")
    st.stop()


def last_run(flow, status=None):
    r = runs[runs.flow_name == flow]
    if status:
        r = r[r.status == status]
    return r.iloc[0] if len(r) else None


def when(ts):
    if ts is None or pd.isna(ts):
        return "never"
    ts = pd.Timestamp(ts).tz_convert("UTC") if pd.Timestamp(ts).tzinfo else pd.Timestamp(ts)
    return f"{ui.fmt_date(ts.date())}, {ts:%H:%M} UTC"


# --- sources -------------------------------------------------------------------
st.subheader("Is the data fresh?")
years = f"model years {vehicles.model_year.min()}–{vehicles.model_year.max()}"
sources = [
    ("EPA fuel economy", years, "load_postgres", "Cars, trims and MPG"),
    ("NHTSA recalls", f"to {ui.fmt_date(dates['recalls_to'])}", "load_postgres", "Recall campaigns"),
    ("NHTSA complaints", f"to {ui.fmt_date(dates['complaints_to'])}", "load_complaints", "Owner complaints"),
    ("EIA gas prices", f"to the week of {ui.fmt_date(dates['prices_to'])}", "load_postgres", "Weekly retail prices"),
    ("Recall outlook", f"as of {ui.fmt_date(dates['outlook_as_of'])}", "recall_radar_score", "Model scores"),
]
for name, runs_to, flow, what in sources:
    latest = last_run(flow)
    ok = last_run(flow, "success")
    word, icon, color = ui.run_status(None if latest is None else latest.status)
    c1, c2, c3 = st.columns([2, 2.2, 3], vertical_alignment="center")
    c1.markdown(f"**{name}**  \n:gray[{what}]")
    c2.markdown(f"Data {runs_to}")
    c3.markdown(f":{color}[{icon} {word}] · last run {when(None if latest is None else latest.finished_at or latest.started_at)}"
                + ("" if latest is None or latest.status == "success"
                   else f"  \n:gray[Last successful run: {when(None if ok is None else ok.finished_at)}]")
                + f"  \n:gray[Pipeline step `{flow}`]")

with st.expander("Recent pipeline runs"):
    table = runs.head(15).assign(
        status=runs.status.map(lambda s: ui.run_status(s)[0]),
        started_at=runs.started_at.map(when), finished_at=runs.finished_at.map(when))
    st.dataframe(table.rename(columns={
        "run_id": "Run", "flow_name": "Step", "started_at": "Started", "finished_at": "Finished",
        "status": "Status", "rows_loaded": "Rows loaded", "rows_rejected": "Rows set aside"}),
        hide_index=True, use_container_width=True)

st.divider()

# --- coverage -----------------------------------------------------------------
st.subheader("How much is covered?")
try:
    notes = queries.score_notes()
    scored = len(notes)
    # Counted over all cars: a car the outlook didn't score (the 2021 Audi A3,
    # which has no EPA data) counts as not checked, as on every other page.
    complaints_checked = sum(queries.complaints_checked(vehicles.vehicle_id, notes).values())
except FileNotFoundError:
    complaints_checked, scored = None, None

total = int(cover["vehicles"])
m1, m2, m3 = st.columns(3)
m1.metric("Cars with a recall lookup", f"{int(cover['recalls_checked']):,} of {total:,}",
          help="The others show recalls as Not checked, never as zero.")
m1.caption(f"{total - int(cover['recalls_checked']):,} cars show recalls as Not checked.")
if complaints_checked is not None:
    m2.metric("Cars with complaints downloaded", f"{complaints_checked:,} of {total:,}")
    m2.caption(f"{total - complaints_checked:,} cars show complaints as Not checked.")
m3.metric("NHTSA cars matched to EPA data", f"{int(cover['nhtsa_with_epa']):,} of {int(cover['nhtsa_vehicles']):,}",
          help="Name matching between NHTSA and EPA (v_source_coverage).")
m3.caption(f"{float(cover['pct_nhtsa_with_epa']):.1f}% matched.")
st.caption("Recalls come from recalls_clean.csv, which looked up only some cars. If the loader switches to "
           "recalls_flat.csv, the real counts appear here with no dashboard change.")

st.divider()

# --- Recall outlook ---------------------------------------------------------------
st.subheader("How the Recall outlook works")
try:
    record = queries.tier_track_record().set_index("risk_level")
    years_label = ui.years_label(record["backtest_years"].iloc[0])
    lines = "\n".join(
        f"- **{ui.tier_label(t)}:** {ui.frequency_range(record.at[t, 'tier_recalled_low'], record.at[t, 'tier_recalled_high'])}"
        for t in ui.TIERS)
    lines += f"\n- **All cars:** {ui.frequency_range(record.at['All cars', 'tier_recalled_low'], record.at['All cars', 'tier_recalled_high'])}"
except (FileNotFoundError, KeyError):
    years_label, lines = "the backtest years", "- The track record file is missing."

if scored is not None:
    unscored = [ui.car_name(r.make, r.model, r.model_year) for r in vehicles.itertuples()
                if r.vehicle_id not in set(notes.vehicle_id)]
    st.write(f"{total:,} cars ({scored:,} with a Recall outlook)."
             + (f" Not scored: the {', the '.join(unscored)}, which has no EPA data." if len(unscored) == 1 else
                (f" Not scored: {len(unscored)} cars without EPA data." if unscored else "")))
st.markdown(f"""
The Recall outlook puts each car in one of three tiers by how likely it is to get a new recall in the
next 12 months, **compared with other cars on the same date**. It is a model estimate, not a safety
rating: a recall is a free repair.

How often model-years in each tier really got a recall within 12 months, {years_label}:

{lines}

What to know:
- **It's about as good as the best simple rule** ("cars that were just launched or just recalled get more
  recalls"), not better. Its value is that it was never far behind whichever rule worked best that year.
- **It works very unevenly by make.** For Honda the tiers said nothing (about 6 in 10 Hondas got a recall
  whatever their tier), and for Audi Higher and Middle meant the same. The dashboard says so next to those cars.
- **The scores are not percentages**, so the dashboard shows tiers and their track record instead.
- **Complaints didn't improve it**, so the model doesn't use them. They are shown separately.
- **The stress tests found** no information leaking from the future; recalls arriving 30 days late barely
  changed results; tiers stayed stable when the training data changed a little; and scoring stops if the
  scores are too alike to rank. They also found the uneven results by make described above.
""")

for title, path in (("Read the full model card", DOCS / "recall_radar_model_card.md"),
                    ("Read the stress tests", DOCS / "recall_radar_stress_tests.md")):
    with st.expander(title):
        if path.exists():
            st.caption(f"From `{path.relative_to(queries.ROOT)}` in the repository.")
            st.markdown(path.read_text())
        else:
            st.write(f"`{path.relative_to(queries.ROOT)}` is not in this copy of the repository.")

st.caption(ui.OUTLOOK_FOOTER)
