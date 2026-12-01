"""Shared pieces of the dashboard: formats, the car identity, provenance labels,
the Recall outlook wording and the one chart theme.

The functions at the top are pure (no Streamlit), so tests/test_dashboard.py
can check them directly. The render helpers at the bottom draw with Streamlit.
"""

import datetime as dt
import html
import math
import re

import altair as alt
import pandas as pd
import streamlit as st

from src.ml.train import make_display_name

# --- design tokens (docs/dashboard_plan.md, "Look") ------------------------
CANVAS = "#F7F8FA"
SURFACE = "#FFFFFF"
INK = "#111827"
INK_2 = "#4B5563"
HAIRLINE = "#E5E7EB"
ACCENT = "#0F4C5C"
MUTED = "#9CA3AF"

# Shortlist colors, in fixed order (slot 1 = first car in the shortlist).
# Okabe-Ito blue, orange, reddish purple, sky blue: no red or green. Checked
# with the dataviz palette validator on #FFFFFF: every pair stays apart for
# protan, deutan and tritan vision (worst all-pairs CVD dE 8.5, normal-vision
# floor 20.0). Orange and sky blue are under 3:1 against white, so a car is
# never told apart by color alone: charts label cars on the data and tables
# name them.
SHORTLIST_COLORS = ["#0072B2", "#E69F00", "#CC79A7", "#56B4E9"]
MAX_SHORTLIST = 4

DEFAULT_REGION = "NUS"
DEFAULT_MILES = 15_000
YEARS_HEADLINE = 5

NOT_CHECKED = "Not checked"

# Provenance labels (data rule 4)
OBSERVED = "Observed"
ESTIMATED = "Estimated"
MODEL = "Model"

OUTLOOK_FOOTER = (
    "Not a safety rating. Recalls are free repairs. "
    "Check your own car's VIN at nhtsa.gov/recalls."
)
NHTSA_RECALLS_URL = "https://www.nhtsa.gov/recalls"
COMPLAINTS_CAVEAT = (
    "Complaints are owner reports, not failure rates. Popular cars get more of them, "
    "and there are no sales numbers to adjust for that."
)

# Internal tier -> (dots, word shown). Never "risk", never red or green.
TIERS = {
    "High": ("●●●", "Higher"),
    "Medium": ("●●○", "Middle"),
    "Low": ("●○○", "Lower"),
}


# --- formats ----------------------------------------------------------------
def is_missing(value):
    return value is None or (isinstance(value, float) and math.isnan(value))


def money(value):
    """$1,802 (whole dollars). Missing stays missing: it is never $0."""
    if is_missing(value):
        return "No estimate"
    return f"${round(float(value)):,}"


def money_range(low, high):
    if is_missing(low) or is_missing(high):
        return "No estimate"
    if round(float(low)) == round(float(high)):
        return money(low)
    return f"{money(low)}–{money(high)}"


def fmt_date(value):
    """Nov 23, 2026"""
    if is_missing(value):
        return "date unknown"
    if isinstance(value, str):
        value = dt.date.fromisoformat(value[:10])
    if isinstance(value, dt.datetime):
        value = value.date()
    return f"{value:%b} {value.day}, {value.year}"


def fmt_miles(miles):
    return f"{int(miles):,} mi/yr"


def round_to(value, step=10):
    return int(step * round(float(value) / step))


# --- car identity -----------------------------------------------------------
def display_model(model):
    """'PRIUS PRIME' -> 'Prius Prime', keeping codes like CR-V, RAV4, ES 350, GT."""

    def word(part):
        if not part or any(ch.isdigit() for ch in part) or len(part) <= 3:
            return part
        return part.capitalize()

    return " ".join("-".join(word(p) for p in token.split("-")) for token in model.split())


def car_name(make, model, year=None):
    name = f"{make_display_name(make)} {display_model(model)}"
    return f"{year} {name}" if year else name


def body_type(vehicle_class):
    """EPA vehicle class -> (short label, Material icon name)."""
    if is_missing(vehicle_class) or not vehicle_class:
        return "Body type not in EPA data", "directions_car"
    vc = re.sub(r"\s*-?\s*[24]WD$", "", vehicle_class).strip()
    size = vc.split()[0] if vc.split()[0] in ("Small", "Standard", "Midsize", "Compact", "Large") else ""
    if "Sport Utility" in vc:
        return f"{size} SUV".strip(), "directions_car"
    if "Pickup" in vc:
        return f"{size} pickup".strip(), "local_shipping"
    if "Minivan" in vc:
        return "Minivan", "airport_shuttle"
    if "Station Wagon" in vc:
        return f"{size} wagon".strip(), "directions_car"
    if "Special Purpose" in vc:
        return "Special purpose", "airport_shuttle"
    if vc == "Two Seaters":
        return "Two-seater", "directions_car"
    if vc.endswith("Cars"):
        return f"{vc[:-5]} car", "directions_car"
    return vc, "directions_car"


def car_identity_markdown(make, model, year, vehicle_class):
    """The one car identity used everywhere: make, model, year and body icon."""
    label, icon = body_type(vehicle_class)
    return f"**{car_name(make, model)}** {year}  \n:material/{icon}: {label}"


# --- "Not checked" rules (data rule 2) --------------------------------------
def recalls_text(count, checked):
    if not checked:
        return NOT_CHECKED
    count = 0 if is_missing(count) else int(count)
    if count == 0:
        return "None found"
    return f"{count} recall" + ("" if count == 1 else "s")


def complaints_text(count, checked):
    if not checked or is_missing(count):
        return NOT_CHECKED
    count = int(count)
    return f"{count:,} report" + ("" if count == 1 else "s")


def fuel_text(fuel_types):
    """Premium is shown as EPA lists it; EPA does not say required or recommended."""
    premium = [f for f in fuel_types if f == "Premium Gasoline"]
    if not fuel_types:
        return "No EPA fuel data"
    if not premium:
        return "Regular"
    if len(premium) == len(fuel_types):
        return "Premium fuel (EPA)"
    return f"Premium fuel (EPA) on {len(premium)} of {len(fuel_types)} trims"


# --- fuel cost headline -----------------------------------------------------
def difference_sentence(cost, reference_cost, reference_name, years=YEARS_HEADLINE):
    """'$2,100 more over 5 years than the 2021 Toyota RAV4'. No winner is named."""
    if is_missing(cost) or is_missing(reference_cost):
        return "No estimate to compare"
    diff = round_to(float(cost) - float(reference_cost), 10)
    if abs(diff) < 50:
        return f"About the same over {years} years as the {reference_name}"
    word = "more" if diff > 0 else "less"
    return f"{money(abs(diff))} {word} over {years} years than the {reference_name}"


# --- Recall outlook wording -------------------------------------------------
def in_ten(share):
    """A share as 'n in 10', rounded (0.6047 -> 6)."""
    return int(math.floor(float(share) * 10 + 0.5))


def frequency_range(low, high):
    a, b = in_ten(low), in_ten(high)
    return f"about {a} in 10" if a == b else f"about {a} to {b} in 10"


def years_label(backtest_years):
    return str(backtest_years).replace("-", "–")


def tier_record_sentence(low, high, backtest_years):
    return (
        f"In {years_label(backtest_years)}, {frequency_range(low, high)} model-years in this "
        "tier got a new recall within 12 months."
    )


def all_cars_sentence(low, high):
    return f"All cars: {frequency_range(low, high)}."


def make_record_sentence(make, share, rows):
    if is_missing(share) or not rows:
        return f"{make_display_name(make)} has no track record in this tier yet."
    return (
        f"{make_display_name(make)} model-years in this tier: about {in_ten(share)} in 10 "
        f"(based on {int(rows):,} quarterly checks)."
    )


REASON_SEPARATOR = "; "  # as written by src/ml/score.py


def split_reasons(top_reasons):
    """'a; b' -> ['a', 'b']; blank or missing -> []."""
    if is_missing(top_reasons) or not str(top_reasons).strip():
        return []
    return [r.strip() for r in str(top_reasons).split(REASON_SEPARATOR) if r.strip()]


def tier_label(risk_level):
    if risk_level not in TIERS:
        return NOT_CHECKED
    dots, word = TIERS[risk_level]
    return f"{dots} {word}"


# --- Explore table ------------------------------------------------------------
# Column names shown in the table. Numbers stay numbers so every column sorts
# correctly; unknown values are NaN here and the page displays them as
# "Not checked" / "No estimate" (never 0).
COL_SHORTLISTED = "✓"
COL_CAR = "Car"
COL_BODY = "Body"
COL_MPG = "Best MPG"
COL_COST_LOW = "Fuel $/yr, low"
COL_COST_HIGH = "Fuel $/yr, high"
COL_RECALLS = "Recalls"
COL_COMPLAINTS = "Complaints 12 mo"
COL_OUTLOOK = "Recall outlook"
NOTE_MARK = " †"
EXPLORE_COLUMNS = [COL_SHORTLISTED, COL_CAR, COL_BODY, COL_MPG, COL_COST_LOW, COL_COST_HIGH,
                   COL_RECALLS, COL_COMPLAINTS, COL_OUTLOOK]

FUEL_ANY = "Any fuel"
FUEL_REGULAR = "Regular only"
FUEL_PREMIUM = "Premium fuel (EPA)"


def explore_rows(cars, outlook, complaints_checked, shortlist):
    """One row per car for the Explore table, indexed by vehicle_id.

    cars: queries.load_explore. outlook: queries.outlook_rows (any subset of
    cars). complaints_checked: {vehicle_id: bool}. Filter fields (make, year,
    body, has_hybrid, has_premium) are kept next to the shown columns.
    """
    tier = outlook.set_index("vehicle_id") if len(outlook) else None
    rows = []
    for c in cars.itertuples():
        level = tier.at[c.vehicle_id, "risk_level"] if tier is not None and c.vehicle_id in tier.index else None
        note = tier.at[c.vehicle_id, "make_tier_note"] if level else None
        label = tier_label(level)
        if level and not is_missing(note) and note:
            label += NOTE_MARK
        rows.append({
            "vehicle_id": c.vehicle_id,
            COL_SHORTLISTED: "✓" if c.vehicle_id in shortlist else "",
            COL_CAR: car_name(c.make, c.model, c.model_year),
            COL_BODY: body_type(c.vehicle_class)[0].replace("Body type not in EPA data", "Not in EPA data"),
            COL_MPG: c.best_combined_mpg,
            COL_COST_LOW: c.min_annual_fuel_cost,
            COL_COST_HIGH: c.max_annual_fuel_cost,
            COL_RECALLS: c.recall_count if c.recalls_checked else None,
            COL_COMPLAINTS: c.complaints_12m if complaints_checked.get(c.vehicle_id) else None,
            COL_OUTLOOK: label,
            "make": c.make,
            "model_year": int(c.model_year),
            "has_hybrid": bool(c.has_hybrid),
            "has_premium": bool(c.has_premium),
        })
    df = pd.DataFrame(rows).set_index("vehicle_id")
    for col in (COL_MPG, COL_COST_LOW, COL_COST_HIGH, COL_RECALLS, COL_COMPLAINTS):
        df[col] = pd.to_numeric(df[col], errors="coerce").astype("float64")
    return df


# Sort options for Explore: column -> (label, low-to-high wording, high-to-low wording).
SORT_OPTIONS = {
    COL_CAR: ("Car", "A to Z", "Z to A"),
    COL_MPG: ("Best MPG", "Lowest first", "Highest first"),
    COL_COST_LOW: ("Fuel $/yr, low", "Cheapest first", "Most expensive first"),
    COL_COST_HIGH: ("Fuel $/yr, high", "Cheapest first", "Most expensive first"),
    COL_RECALLS: ("Recalls", "Fewest first", "Most first"),
    COL_COMPLAINTS: ("Complaints 12 mo", "Fewest first", "Most first"),
    COL_OUTLOOK: ("Recall outlook", "Lower first", "Higher first"),
}
_TIER_ORDER = {"Low": 0, "Medium": 1, "High": 2}


def sort_cars(df, column, descending=False):
    """Sort Explore rows. Unknown values (NaN, or "Not checked" for the
    outlook) always go last, whichever direction; ties fall back to the car name."""
    if column == COL_CAR:
        return df.sort_values(COL_CAR, ascending=not descending, kind="stable")
    if column == COL_OUTLOOK:
        rank = {TIERS[k][1]: v for k, v in _TIER_ORDER.items()}
        key = df[COL_OUTLOOK].str.replace(NOTE_MARK, "", regex=False).str.split(" ", n=1).str[-1].map(rank)
    else:
        key = df[column]
    order = (pd.DataFrame({"key": pd.to_numeric(key, errors="coerce"), "car": df[COL_CAR]}, index=df.index)
             .sort_values(["key", "car"], ascending=[not descending, True], na_position="last", kind="stable"))
    return df.loc[order.index]


UNKNOWN_TEXT = {"No EPA data", "No estimate", NOT_CHECKED}


def explore_display(df):
    """The Explore table as text, so unknowns read "Not checked" / "No estimate"
    / "No EPA data" (never 0, never "None"). Sorting is done by sort_cars."""
    out = df[EXPLORE_COLUMNS].copy()

    def fmt(col, pattern, unknown):
        out[col] = df[col].map(lambda v: unknown if is_missing(v) else pattern.format(v))

    fmt(COL_MPG, "{:g}", "No EPA data")
    fmt(COL_COST_LOW, "${:,.0f}", "No estimate")
    fmt(COL_COST_HIGH, "${:,.0f}", "No estimate")
    fmt(COL_RECALLS, "{:,.0f}", NOT_CHECKED)
    fmt(COL_COMPLAINTS, "{:,.0f}", NOT_CHECKED)
    return out


def filter_cars(df, makes=(), years=(), bodies=(), hybrid_only=False, fuel=FUEL_ANY):
    """Empty filter lists mean "all"."""
    keep = pd.Series(True, index=df.index)
    if makes:
        keep &= df["make"].isin(makes)
    if years:
        keep &= df["model_year"].isin(years)
    if bodies:
        keep &= df[COL_BODY].isin(bodies)
    if hybrid_only:
        keep &= df["has_hybrid"]
    if fuel == FUEL_REGULAR:
        keep &= ~df["has_premium"] & df[COL_COST_LOW].notna()
    elif fuel == FUEL_PREMIUM:
        keep &= df["has_premium"]
    return df[keep]


def toggle_shortlist(shortlist, vehicle_id, limit=MAX_SHORTLIST):
    """Add a car, or remove it if it is already there. Returns (new list, message)."""
    if vehicle_id in shortlist:
        return [v for v in shortlist if v != vehicle_id], None
    if len(shortlist) >= limit:
        return list(shortlist), f"Your shortlist already has {limit} cars. Remove one to add another."
    return list(shortlist) + [vehicle_id], None


# --- Car profile: complaints ---------------------------------------------------
def part_name(component):
    """'AIR BAGS:SENSOR:OCCUPANT' -> 'Air bags' (the top-level part only)."""
    top = str(component).split(":")[0].strip()
    return top.capitalize() if top else "Unknown part"


def _as_of(as_of):
    return pd.Timestamp(as_of).normalize()


def complaint_months(complaints, as_of, months=36):
    """Reports per calendar month for the last `months` months up to as_of.
    Months with no reports are 0: these are cars whose complaints were checked."""
    end = _as_of(as_of).to_period("M")
    index = pd.period_range(end=end, periods=months, freq="M")
    if len(complaints):
        counts = pd.to_datetime(complaints["received_date"]).dt.to_period("M").value_counts()
    else:
        counts = pd.Series(dtype="int64")
    out = pd.DataFrame({"month": index.to_timestamp(), "reports": [int(counts.get(p, 0)) for p in index]})
    return out


def top_parts(complaints, as_of, months=12, n=5):
    """The parts named most in the last `months` months. A complaint naming a
    part twice counts once; a complaint naming two parts counts for both."""
    start = _as_of(as_of) - pd.DateOffset(months=months)
    recent = complaints[pd.to_datetime(complaints["received_date"]) > start] if len(complaints) else complaints
    if not len(recent):
        return pd.DataFrame(columns=["part", "reports", "share"])
    parts = recent.apply(
        lambda r: sorted({part_name(c) for c in str(r["components"] or "").split(";") if c.strip()}), axis=1)
    counts = parts.explode().dropna().value_counts()
    out = counts.head(n).rename_axis("part").reset_index(name="reports")
    out["share"] = out["reports"] / len(recent)
    return out


def complaint_trend(complaints, as_of, window=6):
    """(last window, the window before, plain sentence)."""
    end = _as_of(as_of)
    dates = pd.to_datetime(complaints["received_date"]) if len(complaints) else pd.Series(dtype="datetime64[ns]")
    mid = end - pd.DateOffset(months=window)
    start = mid - pd.DateOffset(months=window)
    recent = int(((dates > mid) & (dates <= end)).sum())
    before = int(((dates > start) & (dates <= mid)).sum())
    if abs(recent - before) <= max(2, 0.1 * max(recent, before)):
        word = "About as many"
    elif recent > before:
        word = "More"
    else:
        word = "Fewer"
    sentence = (f"{word} reports in the last {window} months ({recent:,}) "
                f"{'as' if word == 'About as many' else 'than'} in the {window} months before ({before:,}).")
    return recent, before, sentence


# --- Fuel costs ------------------------------------------------------------------
PRICE_RISE = 0.50


def fuel_cost(miles, mpg, price):
    """Yearly cost of driving `miles` at `mpg` with gas at `price` $/gal."""
    if is_missing(mpg) or not mpg or is_missing(price):
        return None
    return float(miles) / float(mpg) * float(price)


def extra_cost_for_rise(miles, mpg, rise=PRICE_RISE):
    """How much more a year if gas costs `rise` $/gal more."""
    return fuel_cost(miles, mpg, rise)


# --- Data and methods ------------------------------------------------------------
# Status colors are allowed here only (system status, never cars), always with
# an icon and a word so color is never the only signal.
STATUS = {
    "success": ("Succeeded", ":material/check_circle:", "green"),
    "running": ("Running", ":material/pending:", "orange"),
    "failed": ("Failed", ":material/error:", "red"),
    None: ("Never run", ":material/help:", "gray"),
}


def run_status(status):
    return STATUS.get(status, STATUS[None])


# --- chart theme ------------------------------------------------------------
@alt.theme.register("autoatlas", enable=True)
def _autoatlas_theme():
    return alt.theme.ThemeConfig(
        {
            "config": {
                "background": SURFACE,
                "font": "Inter",
                "view": {"stroke": None},
                "title": {"font": "Inter", "fontSize": 16, "fontWeight": 600, "color": INK,
                          "anchor": "start", "subtitleColor": INK_2, "subtitleFontSize": 12},
                "axis": {"labelColor": INK_2, "titleColor": INK_2, "labelFontSize": 12,
                         "titleFontSize": 12, "titleFontWeight": 400, "gridColor": HAIRLINE,
                         "domainColor": HAIRLINE, "tickColor": HAIRLINE},
                "legend": {"labelColor": INK_2, "labelFontSize": 12, "titleFontSize": 12,
                           "titleColor": INK_2, "titleFontWeight": 400},
                "text": {"font": "Inter", "fontSize": 12, "color": INK},
            }
        }
    )


# --- render helpers (Streamlit) ---------------------------------------------
CSS = f"""
<style>
.aa-num {{ font-variant-numeric: tabular-nums; }}
.aa-context {{ color: {INK_2}; font-size: 12px; font-variant-numeric: tabular-nums; }}
.aa-prov {{ display: inline-block; font-size: 12px; color: {INK_2}; border: 1px solid {HAIRLINE};
           border-radius: 4px; padding: 0 6px; line-height: 18px; background: {SURFACE};
           white-space: nowrap; }}
.aa-prov-none {{ border-style: dashed; }}
.aa-table {{ width: 100%; border-collapse: separate; border-spacing: 0; table-layout: fixed;
            font-size: 14px; color: {INK}; font-variant-numeric: tabular-nums; }}
.aa-table th, .aa-table td {{ padding: 8px 12px; vertical-align: top; text-align: left;
            border-bottom: 1px solid {HAIRLINE}; overflow-wrap: anywhere; }}
.aa-table thead th {{ position: sticky; top: 0; z-index: 2; background: {CANVAS};
            font-weight: 600; border-bottom: 1px solid {INK}; }}
.aa-table .aa-row-label {{ color: {INK_2}; }}
.aa-table .aa-group td {{ padding-top: 32px; border-bottom: 1px solid {HAIRLINE}; }}
.aa-group-title {{ font-size: 16px; font-weight: 600; color: {INK}; margin-right: 8px; }}
.aa-group-meta {{ font-size: 12px; color: {INK_2}; }}
.aa-swatch {{ display: inline-block; width: 10px; height: 10px; border-radius: 2px;
             margin-right: 8px; vertical-align: baseline; }}
.aa-headline {{ font-size: 28px; font-weight: 600; line-height: 1.2; }}
.aa-sub {{ font-size: 12px; color: {INK_2}; }}
.aa-muted {{ color: {MUTED}; }}
.aa-dots {{ letter-spacing: 2px; }}
.aa-note {{ font-size: 12px; color: {INK_2}; margin-top: 4px; }}
.aa-lead {{ font-size: 14px; color: {INK}; margin-bottom: 4px; }}
.aa-footer {{ font-size: 12px; color: {INK_2}; }}
.aa-footer a {{ color: {ACCENT}; }}
</style>
"""


def inject_css():
    st.html(CSS)


def provenance(kind, detail=None):
    """Small label: Observed · NHTSA, Estimated, Model, Not checked."""
    text = kind if not detail else f"{kind} · {detail}"
    extra = " aa-prov-none" if kind == NOT_CHECKED else ""
    return f'<span class="aa-prov{extra}">{html.escape(text)}</span>'


def esc(value):
    return html.escape(str(value))


def outlook_cell(row):
    """Recall outlook for one car, as HTML for a table cell.

    row: risk_level, make, tier_recalled_low/high, backtest_years,
    make_tier_recalled, make_tier_rows, make_tier_status, make_tier_note.
    """
    level = row.get("risk_level")
    if level not in TIERS:
        return provenance(NOT_CHECKED) + '<div class="aa-note">This car has no Recall outlook yet.</div>'
    dots, word = TIERS[level]
    note = row.get("make_tier_note")
    note = None if is_missing(note) or not note else note
    greyed = row.get("make_tier_status") == "not_separated"
    tier_html = (
        f'<div><span class="aa-dots{" aa-muted" if greyed else ""}" aria-hidden="true">{dots}</span> '
        f'<span class="{"aa-muted" if greyed else ""}">{word}</span></div>'
    )
    parts = []
    if note and greyed:
        parts += [f'<div class="aa-lead">{esc(note)}</div>', tier_html]
    else:
        parts.append(tier_html)
        if note:
            parts.append(f'<div class="aa-note">{esc(note)}</div>')
    if not is_missing(row.get("tier_recalled_low")):
        parts.append(
            '<div class="aa-note">'
            + esc(tier_record_sentence(row["tier_recalled_low"], row["tier_recalled_high"], row["backtest_years"]))
            + "</div>"
        )
    parts.append(
        '<div class="aa-note">'
        + esc(make_record_sentence(row["make"], row.get("make_tier_recalled"), row.get("make_tier_rows")))
        + "</div>"
    )
    return "".join(parts)
