"""Shared pieces of the dashboard: formats, the car identity, provenance labels,
the Recall outlook wording and the one chart theme.

The functions at the top are pure (no Streamlit), so tests/test_dashboard.py
can check them directly. The render helpers at the bottom draw with Streamlit.
"""

import base64
import datetime as dt
from decimal import ROUND_HALF_UP, Decimal, localcontext
import html
import math
import re
from pathlib import Path

import altair as alt
import pandas as pd
import streamlit as st

from src.ml.train import make_display_name

# --- design tokens (docs/dashboard_plan.md, "Look") ------------------------
CANVAS = "#F6F5F1"   # warm off-white (Visual identity, point 1)
SURFACE = "#FFFFFF"
INK = "#1C1917"     # warm near-black (stone), to match the warm canvas
INK_2 = "#57534E"   # warm secondary text
HAIRLINE = "#E6E3DC"
ACCENT = "#0F4C5C"   # also the teal of the Home and Car profile bands
MINT = "#5DCAA5"     # buttons and note dots on the teal band
MINT_INK = "#04342C" # text on MINT
MUTED = "#A8A29E"   # warm gray for hollow dots and dashed lines (not text)
PREMIUM_LINE = "#948E89"  # Fuel costs: the premium-gas line (3.24:1 on white)
BAND_CARD = "#165A6B"  # note cards on the teal band: a slightly lighter teal
BAND_LINE = "rgba(255,255,255,0.28)"  # hairlines on the teal band
# Monospace, for the drawing's data labels only. Loaded by the theme's codeFont
# (.streamlit/config.toml).
MONO = "'JetBrains Mono', ui-monospace, SFMono-Regular, Menlo, monospace"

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


def whole_dollars(value):
    """Whole dollars, as money() shows them (and the export)."""
    return round(float(value))


def money(value):
    """$1,802 (whole dollars). Missing stays missing: it is never $0."""
    if is_missing(value):
        return "No estimate"
    return f"${whole_dollars(value):,}"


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
    """'a; b' -> ['a', 'b']; blank -> [] (nothing pushed the outlook up);
    missing -> None (not saved for this scoring run, so nothing can be said)."""
    if is_missing(top_reasons):
        return None
    if not str(top_reasons).strip():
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
COL_FUEL = "Fuel per year"
NOTE_MARK = " †"
EXPLORE_COLUMNS = [COL_SHORTLISTED, COL_CAR, COL_BODY, COL_MPG, COL_COST_LOW, COL_COST_HIGH,
                   COL_RECALLS, COL_COMPLAINTS, COL_OUTLOOK]
# Browse cars shows five data columns (docs/dashboard_design.md, "Browse cars");
# complaints and the high end of the fuel range live on Compare and the profile.
BROWSE_COLUMNS = [COL_SHORTLISTED, COL_CAR, COL_FUEL, COL_MPG, COL_RECALLS, COL_OUTLOOK]


def dots_text(share):
    """Ten dots as text for a table cell: '●●●○○○○○○○' (3 in 10)."""
    n = 0 if is_missing(share) else in_ten(share)
    return "●" * n + "○" * (10 - n)

FUEL_ANY = "Any fuel"
FUEL_REGULAR = "Regular only"
FUEL_PREMIUM = "Premium fuel (EPA)"


def explore_rows(cars, outlook, complaints_checked, shortlist, by_make=None):
    """One row per car for the Explore table, indexed by vehicle_id.

    cars: queries.load_explore. outlook: queries.outlook_rows (any subset of
    cars). complaints_checked: {vehicle_id: bool}. Filter fields (make, year,
    body, has_hybrid, has_premium) are kept next to the shown columns. With
    by_make (tier_track_record_by_make.csv) the outlook shows ten dots for the
    make's record and the tier word, e.g. '●●●○○○○○○○ Lower'.
    """
    tier = outlook.set_index("vehicle_id") if len(outlook) else None
    rows = []
    for c in cars.itertuples():
        level = tier.at[c.vehicle_id, "risk_level"] if tier is not None and c.vehicle_id in tier.index else None
        note = tier.at[c.vehicle_id, "make_tier_note"] if level else None
        label = tier_label(level)
        if level and by_make is not None:
            m = by_make[(by_make.make == c.make) & (by_make.risk_level == level)]
            status = m.make_tier_status.iloc[0] if len(m) else None
            share = outlook_share(level, m.make_tier_recalled.iloc[0] if len(m) else None,
                                  m.make_recalled.iloc[0] if len(m) else None, status)
            label = f"{dots_text(share)} {TIERS[level][1]}"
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
    COL_COST_LOW: ("Fuel per year", "Cheapest first", "Most expensive first"),  # sorted by the low end
    COL_MPG: ("Best MPG", "Lowest first", "Highest first"),
    COL_RECALLS: ("Recalls", "Fewest first", "Most first"),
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
    """The Browse cars table as text, so unknowns read "Not checked" / "No
    estimate" / "No EPA data" (never 0, never "None"). Sorting is done by sort_cars."""
    out = pd.DataFrame(index=df.index)
    out[COL_SHORTLISTED] = df[COL_SHORTLISTED]
    out[COL_CAR] = df[COL_CAR]
    out[COL_FUEL] = [money_range(lo, hi) for lo, hi in zip(df[COL_COST_LOW], df[COL_COST_HIGH])]
    out[COL_MPG] = df[COL_MPG].map(lambda v: "No EPA data" if is_missing(v) else f"{v:g}")
    out[COL_RECALLS] = df[COL_RECALLS].map(lambda v: NOT_CHECKED if is_missing(v) else f"{v:,.0f}")
    out[COL_OUTLOOK] = df[COL_OUTLOOK]
    return out


# Browse cars: the car name links to its profile. The name rides in the link's
# fragment and LinkColumn shows it (display_text is a regex on the link).
PROFILE_LINK_TEXT = r"#(.+)$"


def profile_link(vehicle_id, name, link_state):
    """'car?region=NUS&miles=15000&profile=TOYOTA%7CRAV4%7C2021#2021 Toyota RAV4'."""
    from urllib.parse import urlencode

    return f"car?{urlencode(link_state | {'profile': vehicle_id}, doseq=True)}#{name}"


def filter_cars(df, makes=(), years=(), bodies=(), hybrid_only=False, fuel=FUEL_ANY, text=""):
    """Empty filter lists mean "all". text matches the make and model (any case)."""
    keep = pd.Series(True, index=df.index)
    for word in str(text or "").lower().split():
        keep &= df[COL_CAR].str.lower().str.contains(word, regex=False)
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


def trend_word(complaints, as_of, window=6):
    """'Rising', 'Falling' or 'Steady', from the same rule as complaint_trend."""
    word = complaint_trend(complaints, as_of, window)[2].split(" reports")[0]
    return {"More": "Rising", "Fewer": "Falling"}.get(word, "Steady")


# --- Compare: fuel cost with a gas price change ------------------------------------
# The database (fuel_cost_by_variant / fuel_cost_by_vehicle) prices each trim as
# miles / combined MPG * price, rounded to cents, and a car's yearly cost as the
# average of its priced trims rounded to whole dollars. These do the same with
# Decimal, including how PostgreSQL rounds a NUMERIC division (pg_div), so at a
# $0 change every number equals the database's to the cent.
def _round_half_up(value, places):
    """PostgreSQL's round(): halves away from zero (all values here are positive)."""
    return value.quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_UP)


def _dscale(x):
    return max(-x.as_tuple().exponent, 0)


def _weight_and_first_digit(x):
    """Position and value of the leading base-10000 digit, as PostgreSQL stores NUMERIC."""
    _, digits, exp = x.normalize().as_tuple()
    text = "".join(map(str, digits))
    point = len(text) + exp           # decimal digits before the point (can be <= 0)
    lead = (-point) % 4               # left-pad so the point falls on a 4-digit boundary
    weight = (point + lead) // 4 - 1
    return weight, int(("0" * lead + text + "0000")[:4])


def pg_div(a, b):
    """a / b the way PostgreSQL computes NUMERIC division (select_div_scale):
    at least 16 significant digits, rounded half away from zero."""
    a, b = Decimal(a), Decimal(b)
    w1, f1 = _weight_and_first_digit(a)
    w2, f2 = _weight_and_first_digit(b)
    qweight = w1 - w2 - (1 if f1 < f2 else 0)
    rscale = min(max(16 - qweight * 4, _dscale(a), _dscale(b), 0), 1000)
    with localcontext() as ctx:
        ctx.prec = 2000
        return _round_half_up(a / b, rscale)


def trim_yearly_cost(miles, mpg, price, gas_change=0.0):
    """One trim's yearly fuel cost in dollars and cents, or None if it can't be priced.
    cost = miles / MPG x (price + change)."""
    if is_missing(mpg) or not mpg or is_missing(price):
        return None
    per_gallon = Decimal(str(price)) + Decimal(str(gas_change))
    return _round_half_up(pg_div(Decimal(int(miles)), Decimal(str(mpg))) * per_gallon, 2)


def car_yearly_cost(trims, miles, gas_change=0.0, trim_id=None):
    """A car's yearly fuel cost: the chosen trim's, or the average of its priced
    trims rounded to whole dollars (as the database does). None if no trim is priced.

    trims: this car's rows from fuel_cost_by_variant. Only trims the database
    priced (annual_fuel_cost not null) count, so EVs and plug-ins stay out.
    """
    priced = trims[trims["annual_fuel_cost"].notna()]
    if trim_id is not None:
        priced = priced[priced["epa_id"] == trim_id]
    costs = [trim_yearly_cost(miles, r.combined_efficiency, r.price_usd_per_gal, gas_change)
             for r in priced.itertuples()]
    costs = [c for c in costs if c is not None]
    if not costs:
        return None
    if trim_id is not None:
        return float(costs[0])
    return float(_round_half_up(pg_div(sum(costs), Decimal(len(costs))), 0))


def cost_race(yearly_by_car, years=YEARS_HEADLINE):
    """Rows (car, year, total) for the cost race: total fuel cost so far, Today = 0."""
    return pd.DataFrame(
        [{"car": car, "year": y, "total": round(yearly * y, 2)}
         for car, yearly in yearly_by_car.items() if yearly is not None
         for y in range(years + 1)]
    )


def round_to_100(value):
    return int(Decimal(str(abs(value))).quantize(Decimal("1E2"), rounding=ROUND_HALF_UP))


def nearest_10(value):
    """A total rounded to the nearest $10, as the screen shows it (and the export)."""
    return int(Decimal(str(value)).quantize(Decimal("1E1"), rounding=ROUND_HALF_UP))


def money_10(value):
    """Totals to the nearest $10: $9,010."""
    return f"${nearest_10(value):,}"


def fuel_answer(totals, years=YEARS_HEADLINE):
    """The Cost to drive answer sentence.

    totals: {car name: 5-year total or None}, in shortlist order. Names are
    like "2021 Toyota RAV4". States one fact; never "best" or "cheaper car".
    """
    known = {k: v for k, v in totals.items() if v is not None}
    missing = [k for k, v in totals.items() if v is None]
    if not known:
        return "None of these cars has EPA fuel data, so there's no cost estimate."
    if len(known) == 1:
        (car, total), = known.items()
        sentence = f"Over {years} years, the {car} costs about {money_10(total)} to fuel."
    else:
        high = max(known, key=known.get)
        low = min(known, key=known.get)
        gap = known[high] - known[low]
        if gap < 100:
            sentence = f"Over {years} years, these cars cost about the same to fuel (within $100)."
        else:
            sentence = (f"Over {years} years, the {high} costs about ${round_to_100(gap):,} more to fuel "
                        f"than the {low}.")
            middle = [car for car in known if car not in (high, low)]
            if middle:
                sentence += f" The {and_list(middle, article='the ')} fall{'s' if len(middle) == 1 else ''} in between."
    for car in missing:
        sentence += f" The {car} has no EPA fuel data, so it isn't included."
    return sentence


def spread_labels(values, min_gap):
    """End-label positions at least min_gap apart (same units as values),
    keeping the order and staying as close to each value as possible.
    Returns positions in the input order."""
    order = sorted(range(len(values)), key=lambda i: values[i])
    pos = [float(values[i]) for i in order]
    for _ in range(len(pos)):  # a few passes settle groups of crowded labels
        for k in range(1, len(pos)):
            if pos[k] - pos[k - 1] < min_gap:
                mid = (pos[k] + pos[k - 1]) / 2
                pos[k - 1], pos[k] = mid - min_gap / 2, mid + min_gap / 2
        for k in range(1, len(pos)):  # keep the order strict after centering
            pos[k] = max(pos[k], pos[k - 1] + min_gap)
    out = [0.0] * len(values)
    for k, i in enumerate(order):
        out[i] = pos[k]
    return out


def differing_rows(rows):
    """Only rows whose values are not all the same. rows: {label: [values]}.
    Returns (kept rows, number hidden)."""
    kept = {label: values for label, values in rows.items() if len(set(map(str, values))) > 1}
    return kept, len(rows) - len(kept)


def hidden_rows_line(hidden):
    if not hidden:
        return ""
    return (f"{hidden} row{'s' if hidden != 1 else ''} hidden because "
            f"{'they are' if hidden != 1 else 'it is'} the same for every car.")


def short_names(cars):
    """{vehicle_id: 'RAV4'} for end labels; adds the year when two models match.
    cars: [(vehicle_id, make, model, year)]."""
    base = {vid: display_model(model) for vid, make, model, year in cars}
    counts = pd.Series(list(base.values())).value_counts()
    return {vid: (f"{base[vid]} {year}" if counts[base[vid]] > 1 else base[vid])
            for vid, make, model, year in cars}


# Checked against the database (every car exists and has EPA fuel data); the
# page still hides a pair if a car is missing, so a reload never breaks it.
POPULAR_COMPARISONS = [
    ("TOYOTA|RAV4|2021", "HONDA|CR-V|2021"),
    ("TOYOTA|RAV4|2021", "BMW|X3|2021"),        # a big fuel cost gap
    ("TOYOTA|CAMRY|2022", "HONDA|ACCORD|2022"),
    ("LEXUS|RX|2023", "BMW|X5|2023"),
]


def popular_comparisons(known_ids):
    return [pair for pair in POPULAR_COMPARISONS if all(v in known_ids for v in pair)]


def start_comparison(vehicle_ids):
    """Fill the shortlist and open Compare (for buttons on Home and Compare)."""
    st.session_state.shortlist = list(vehicle_ids)[:MAX_SHORTLIST]
    st.switch_page("views/compare.py")


SEARCH_PLACEHOLDER = "Search a car, e.g. 2021 RAV4"


def car_search(labels, key):
    """The search bar: a search icon, the car field (up to 4 cars) and the
    "Compare" button on one white row. The button is never disabled: with
    nothing picked it says "Pick at least one car." Returns the picks."""
    with st.container(horizontal=True, vertical_alignment="center", key=f"searchbar_{key}"):
        st.html('<span class="aa-icon" aria-hidden="true">search</span>', width="content")
        picked = st.multiselect("Search a car", list(labels), key=f"{key}_search", format_func=labels.get,
                                max_selections=MAX_SHORTLIST, placeholder=SEARCH_PLACEHOLDER,
                                label_visibility="collapsed", width="stretch")
        with st.container(key=f"mint_{key}", width="content"):
            clicked = st.button("Compare", type="primary", key=f"{key}_go")
    if clicked and picked:
        start_comparison(picked)
    if clicked and not picked:
        st.html('<div class="aa-band-msg" role="status">Pick at least one car.</div>')
    return picked


POPULAR_CHIPS = 3


def popular_buttons(labels, key):
    """Short outlined chips ("RAV4 vs CR-V"), one per popular comparison, with
    the full names in the tooltip: fills the shortlist and opens Compare."""
    pairs = popular_comparisons(set(labels))[:POPULAR_CHIPS]
    if not pairs:
        return
    st.html('<div class="aa-small" style="margin-top:16px">Popular comparisons</div>')
    with st.container(horizontal=True, key=f"chips_{key}"):
        for a, b in pairs:
            if st.button(short_chip(a, b), key=f"{key}_pop_{a}_{b}", help=f"{labels[a]} vs {labels[b]}"):
                start_comparison([a, b])


def car_search_and_popular(labels, key):
    car_search(labels, key)
    popular_buttons(labels, key)


STATIC_DIR = Path(__file__).resolve().parent / "static"


# --- the annotated car (Visual identity, points 3 and 6) ---------------------------
FEATURED_CAR = "TOYOTA|RAV4|2021"


def fuel_note(yearly):
    return "no EPA fuel data" if is_missing(yearly) else f"{money(yearly)} a year"


def recalls_note(count, checked, latest_part=None, latest_date=None):
    """'1 · air bags, 2023', 'none found' or 'not checked yet' (never 0 for unknown)."""
    if not checked:
        return "not checked yet"
    count = 0 if is_missing(count) else int(count)
    if count == 0:
        return "none found"
    if latest_part and not is_missing(latest_date):
        return f"{count} · {str(latest_part).lower()}, {pd.Timestamp(latest_date).year}"
    return f"{count}"


def outlook_note(share, status=None, risk_level=None):
    """The drawing's outlook note. A car with a tier but no track record
    (files missing, or from another scoring run) shows its tier word."""
    if is_missing(share):
        return f"{TIERS[risk_level][1].lower()} outlook" if risk_level in TIERS else "not scored yet"
    if status == "not_separated":
        return f"about {in_ten(share)} in 10, whatever the tier"
    return f"about {in_ten(share)} in 10"


def complaints_note(top_part, checked):
    if not checked:
        return "not checked yet"
    return str(top_part).lower() if top_part else "no reports in 12 months"


# Where each note points on the drawing, and where its card sits (viewBox 760 x 330).
_NOTE_SLOTS = [
    {"dot": (204, 148), "label": (6, 22)},     # Fuel -> the fuel door, rear quarter
    {"dot": (320, 62), "label": (240, 0)},     # Recall outlook -> the roof
    {"dot": (588, 138), "label": (566, 30)},   # Recalls -> the hood
    {"dot": (540, 216), "label": (590, 272)},  # Owners name most -> the front wheel
]
_NOTE_W, _NOTE_H = 150, 50  # a note card's size in viewBox units, for the leader lines

# A modern small SUV, side view, facing right; no brand features. One smooth
# outline (short overhangs, a sloping rear window, a raked windshield, a short
# hood, ground clearance under the sills), one sleek window line, and large
# wheels. The body is shaded with thin parallel contour lines, like the band's
# map contours.
_CAR_OUTLINE = (
    "M179,206 L163,206 C153,206 148,199 148,189 L148,136 C148,124 153,114 162,107 "
    "L212,72 C220,66 230,62 242,62 L404,61 C424,61 440,66 453,75 L530,124 "
    "C538,129 548,132 559,133 L612,141 C628,143 639,153 641,167 L643,190 "
    "C643,200 637,206 627,206 L593,206 A54,54 0 1 0 487,206 L285,206 A54,54 0 1 0 179,206 Z"
)
_CAR_WINDOW = (
    "M198,110 C200,101 206,93 214,88 L230,79 C238,74 246,72 256,72 L400,70 "
    "C416,70 428,74 439,81 L512,124 L210,126 C202,126 197,120 198,110 Z"
)
_CAR_DETAILS = [
    "M184,150 L594,156",            # shoulder line
    "M352,71 L348,125",             # the one door pillar
    "M348,129 L346,200",            # door shut line
    "M150,146 L160,144",            # tail light
    "M624,152 L640,156",            # head light
]
_WHEELS = [(232, 216), (540, 216)]
_WHEEL_R, _RIM_R = 46, 27
_GROUND_Y = 262


def _contour_lines(top=62, bottom=208, step=7):
    """Thin parallel lines across the body, gently curved like map contours."""
    return [f"M120,{y} C300,{y - 9} 470,{y + 9} 680,{y - 2}" for y in range(top, bottom, step)]


def _svg_data_uri(svg):
    return "data:image/svg+xml;base64," + base64.b64encode(svg.encode("utf-8")).decode("ascii")


def annotated_car_html(notes, title, animate=True):
    """The SUV drawing with up to four notes: [(label, value)] in the order
    Fuel, Recall outlook, Recalls, Owners name most. On the teal band.

    st.html's sanitizer removes <svg> elements, so the lines, leader lines and
    dots are an SVG image (a data URI) and the notes are real HTML cards on top
    of it (read as text). The outline draws on once and the notes fade in,
    unless the browser asks for reduced motion.
    """
    draw = " class='d'" if animate else ""
    contours = "".join(f"<path d='{d}'/>" for d in _contour_lines())
    body = (
        "<defs><clipPath id='body'><path d='" + _CAR_OUTLINE + "'/></clipPath>"
        "<mask id='glass'><rect width='760' height='330' fill='white'/>"
        "<path d='" + _CAR_WINDOW + "' fill='black'/></mask></defs>"
        "<g clip-path='url(#body)' mask='url(#glass)' class='t'>" + contours + "</g>"
        f"<path d='{_CAR_OUTLINE}' pathLength='1'{draw}/>"
        f"<path d='{_CAR_WINDOW}' pathLength='1'{draw}/>"
        + "".join(f"<path d='{d}' pathLength='1'{draw}/>" for d in _CAR_DETAILS)
    )
    for cx, cy in _WHEELS:
        body += (f"<circle cx='{cx}' cy='{cy}' r='{_WHEEL_R}' pathLength='1'{draw}/>"
                 f"<circle cx='{cx}' cy='{cy}' r='{_RIM_R}' pathLength='1'{draw}/>"
                 f"<circle cx='{cx}' cy='{cy}' r='5' pathLength='1'{draw}/>")
    marks, cards = "", []
    for i, (label, value) in enumerate(notes[: len(_NOTE_SLOTS)]):
        (dx, dy), (lx, ly) = _NOTE_SLOTS[i]["dot"], _NOTE_SLOTS[i]["label"]
        # The leader line meets the card's nearest edge, at its middle.
        ax = min(max(dx, lx + 12), lx + _NOTE_W - 12)
        ay = ly + _NOTE_H if ly + _NOTE_H < dy else ly
        delay = f"{0.9 + 0.15 * i:.2f}s"
        marks += (f"<g class='n' style='animation-delay:{delay}'>"
                  f"<line x1='{dx}' y1='{dy}' x2='{ax}' y2='{ay}' stroke='white' stroke-opacity='0.6'/>"
                  f"<circle cx='{dx}' cy='{dy}' r='4.5' fill='{MINT}'/></g>")
        cards.append(
            f'<div class="aa-note-in aa-note" style="left:{lx / 7.6:.2f}%;top:{ly / 3.3:.2f}%;'
            f'animation-delay:{delay}"><div class="aa-note-label">{html.escape(label.upper())}</div>'
            f'<div class="aa-note-value">{html.escape(value)}</div></div>')
    style = ("<style>.c{fill:none;stroke:#fff;stroke-width:2;stroke-linejoin:round;stroke-linecap:round}"
             ".t path{fill:none;stroke:#fff;stroke-opacity:.3;stroke-width:1}"
             ".d{stroke-dasharray:1;stroke-dashoffset:1;animation:draw 1.2s ease-out forwards}"
             ".n{opacity:0;animation:fade .5s ease-out forwards}"
             "@keyframes draw{to{stroke-dashoffset:0}}@keyframes fade{to{opacity:1}}"
             "@media (prefers-reduced-motion: reduce){.d{animation:none;stroke-dashoffset:0}"
             ".n{animation:none;opacity:1}}</style>")
    if not animate:
        style = style.replace(".n{opacity:0;", ".n{opacity:1;")

    def svg(with_marks):
        return (f"<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 760 330'>{style}"
                f"<line x1='96' y1='{_GROUND_Y}' x2='700' y2='{_GROUND_Y}' stroke='white' stroke-opacity='0.3'/>"
                f"<g class='c'>{body}</g>{marks if with_marks else ''}</svg>")

    summary = "; ".join(f"{label}: {value}" for label, value in notes)
    # On a phone the cards can't fit around the car, so a plain drawing shows and
    # the cards become a grid under it (see .aa-car-plain in identity_css).
    return (f'<div class="aa-car" role="group" aria-label="{html.escape(title)}">'
            f'<img class="aa-car-full" src="{_svg_data_uri(svg(True))}" alt="" aria-hidden="true">'
            f'<img class="aa-car-plain" src="{_svg_data_uri(svg(False))}" alt="" aria-hidden="true">'
            f'{"".join(cards)}<span class="aa-sr">{html.escape(summary)}</span></div>')


def car_notes(vid, region, miles, with_complaints=False):
    """The live notes for the annotated car, from the same queries as Compare.
    Raises queries.DatabaseUnavailable if the database can't be reached."""
    from dashboard import queries  # imported here: components stays usable without a database

    car = queries.comparison((vid,), region, int(miles)).iloc[0]
    history = queries.recall_history(vid)
    latest = history.iloc[0] if len(history) else None
    latest_part = (part_name(str(latest.components).split(";")[0]) if latest is not None else None)
    notes = [("Fuel", fuel_note(car.avg_annual_fuel_cost))]
    share, status, level = None, None, None
    tiers = queries.outlook_tiers((vid,))
    if len(tiers):
        level = tiers.risk_level.iloc[0]
        try:
            by_make = queries.tier_track_record_by_make()
            m = by_make[(by_make.make == car.make) & (by_make.risk_level == level)]
        except FileNotFoundError:
            m = pd.DataFrame()
        if len(m):
            status = m.make_tier_status.iloc[0]
            share = outlook_share(level, m.make_tier_recalled.iloc[0], m.make_recalled.iloc[0], status)
    notes.append(("Recall outlook", outlook_note(share, status, level)))
    notes.append(("Recalls", recalls_note(car.recall_count, bool(car.recalls_checked), latest_part,
                                          latest.report_date if latest is not None else None)))
    if with_complaints:
        try:
            checked = queries.complaints_checked([vid], queries.score_notes())[vid]
        except FileNotFoundError:
            checked = queries.complaints_checked([vid], None, queries.cars_with_complaints())[vid]
        dates = queries.data_dates(region)
        parts = top_parts(queries.complaints(vid), dates["complaints_to"]) if checked else pd.DataFrame()
        notes.append(("Owners name most", complaints_note(parts.part.iloc[0] if len(parts) else None, checked)))
    return notes


def contour_background():
    """Faint map contour lines (white, about 7% opacity) as a CSS background image."""
    lines = []
    for i, (y, amp) in enumerate([(40, 18), (95, 26), (150, 20), (205, 30), (260, 22), (315, 28), (370, 18)]):
        shift = 120 * (i % 3)
        lines.append(f"M-50,{y} C{150 + shift},{y - amp} {350 + shift},{y + amp} {600 + shift},{y} "
                     f"S{1000 + shift},{y - amp} 1300,{y}")
    svg = ("<svg xmlns='http://www.w3.org/2000/svg' width='1200' height='400' viewBox='0 0 1200 400'>"
           + "".join(f"<path d='{d}' fill='none' stroke='white' stroke-opacity='0.07' stroke-width='1.5'/>"
                     for d in lines) + "</svg>")
    return f'url("{_svg_data_uri(svg)}")'


def home_eyebrow(vehicles):
    """'560 cars · 7 makes · 2020–2025 models', computed from the car list."""
    years = vehicles["model_year"]
    span = f"{years.min()}" if years.min() == years.max() else f"{years.min()}–{years.max()}"
    cars, makes = len(vehicles), vehicles["make"].nunique()
    return f"{cars:,} car{'s' if cars != 1 else ''} · {makes} make{'s' if makes != 1 else ''} · {span} models"


# --- Compare: recall history sentence ----------------------------------------------
def recall_answer(cars):
    """cars: [(name, recall count, checked)] in shortlist order. Database counts
    only; "hasn't been checked yet" for not checked; never a guess."""
    clauses = []
    for name, count, checked in cars:
        if not checked:
            continue
        count = 0 if is_missing(count) else int(count)
        if count == 0:
            clauses.append(f"no recalls were found for the {name}")
        else:
            clauses.append(f"the {name} has had {count} recall{'s' if count != 1 else ''}")
    parts = []
    if clauses:
        joined = clauses[0] if len(clauses) == 1 else ", ".join(clauses[:-1]) + " and " + clauses[-1]
        parts.append(joined[0].upper() + joined[1:] + ".")
    unchecked = [name for name, _, checked in cars if not checked]
    if unchecked:
        names = " and ".join(f"the {n}" for n in unchecked) if len(unchecked) <= 2 else (
            ", ".join(f"the {n}" for n in unchecked[:-1]) + " and the " + unchecked[-1])
        verb = "hasn't" if len(unchecked) == 1 else "haven't"
        parts.append(f"{names[0].upper() + names[1:]} {verb} been checked yet.")
    return " ".join(parts)


# --- Recall outlook: ten dots ----------------------------------------------------
def ten_dots_html(share, muted=False, size=14):
    """Ten circles, the first in_ten(share) filled. An icon array people can
    count; the aria-label says "3 out of 10"."""
    n = in_ten(share) if not is_missing(share) else 0
    fill, ring = (MUTED, MUTED) if muted else (INK, MUTED)
    dots = "".join(
        f'<span style="display:inline-block;width:{size}px;height:{size}px;border-radius:50%;'
        f'box-sizing:border-box;margin-right:4px;'
        + (f'background:{fill};"></span>' if i < n else f'border:1.5px solid {ring};"></span>')
        for i in range(10))
    return f'<span class="aa-dots10" role="img" aria-label="{n} out of 10">{dots}</span>'


def outlook_share(risk_level, make_tier_recalled, make_recalled, status):
    """Which share the dots show: the make's record for this tier, or for a
    make the tiers don't separate, the make's overall record."""
    if status == "not_separated":
        return make_recalled
    return make_tier_recalled


def outlook_sentence(make, risk_level, share, status, backtest_years):
    years = years_label(backtest_years)
    make_name = make_display_name(make)
    if is_missing(share):
        return f"No track record is available for {make_name} model-years with this outlook."
    if status == "not_separated":
        return (f"About {in_ten(share)} in 10 {make_name} model-years got a new recall within 12 months, "
                f"whatever their outlook ({years}).")
    word = TIERS[risk_level][1]
    return (f"About {in_ten(share)} in 10 {make_name} model-years with a {word} outlook got a new recall "
            f"within 12 months ({years}).")


def campaign_vehicles(vehicles_affected):
    """'about 1.2 million vehicles' (two significant figures), or '' when the
    campaign's size is unknown (empty, or 0). Never '0 vehicles'."""
    if is_missing(vehicles_affected):
        return ""
    n = int(vehicles_affected)
    if n <= 0:
        return ""
    if n >= 1_000_000:
        millions = f"{n / 1_000_000:.1f}".rstrip("0").rstrip(".")
        return f"about {millions} million vehicles"
    if n < 100:
        return f"{n} vehicle{'s' if n != 1 else ''}"
    rounded = int(round(n, 2 - len(str(n))))  # two significant figures: 1,234 -> 1,200
    return f"about {rounded:,} vehicles"


# NHTSA's POTAFF is the campaign's total across every model it covers, not a
# count for one car, so both wordings say so.
def campaign_size_text(vehicles_affected):
    """For the recall list: 'Campaign covers about 1.2 million vehicles across all models', or ''."""
    vehicles = campaign_vehicles(vehicles_affected)
    return f"Campaign covers {vehicles} across all models" if vehicles else ""


def campaign_size_tooltip(vehicles_affected):
    """For the timeline tooltip: 'Campaign size: about 1.2 million vehicles (all models)', or ''."""
    vehicles = campaign_vehicles(vehicles_affected)
    return f"Campaign size: {vehicles} (all models)" if vehicles else ""


def campaign_line(campaign_number, vehicles_affected):
    """The tooltip's campaign line: the number, then the size when it is known."""
    size = campaign_size_tooltip(vehicles_affected)
    return f"{campaign_number} · {size}" if size else str(campaign_number)


def recall_timeline_chart(rows, end_date):
    """One row per car: a dot per recall campaign by report date (same-month
    recalls are offset so they stay countable), a dashed line with "Not checked"
    for a car never looked up, and "No recalls found" for a checked car with none.

    rows: [{"name", "color", "checked", "history"}] where history is the car's
    v_recall_history rows. Returns an Altair chart about 48px tall per car.
    """
    import json

    n = len(rows)
    end = pd.Timestamp(end_date)
    firsts = [pd.Timestamp(r["history"].report_date.min()) for r in rows if r["checked"] and len(r["history"])]
    first = min(firsts or [end])
    start = min(pd.Timestamp("2020-01-01"), pd.Timestamp(first.year, 1, 1))
    dots, lines = [], []
    for row, car in enumerate(rows):
        h = car["history"]
        status = "" if car["checked"] and len(h) else ("No recalls found" if car["checked"] else NOT_CHECKED)
        lines.append({"row": row, "start": start, "end": end, "dashed": not car["checked"], "status": status,
                      "mid": start + (end - start) / 2})
        if not car["checked"]:
            continue
        h = h.assign(month=pd.to_datetime(h.report_date).dt.to_period("M"))
        for _, group in h.groupby("month"):
            k = len(group)
            for i, r in enumerate(group.itertuples()):
                parts = "; ".join(sorted({part_name(c) for c in str(r.components).split(";")}))
                summary = str(r.summary or "No summary in NHTSA data.")
                dots.append({"row": row + (i - (k - 1) / 2) * 0.22, "date": pd.Timestamp(r.report_date),
                             "car": car["name"], "when": fmt_date(r.report_date), "parts": parts,
                             "summary": summary[:160] + ("…" if len(summary) > 160 else ""),
                             "remedy": str(r.remedy or "Not stated.")[:160],
                             "campaign": campaign_line(r.campaign_number,
                                                       getattr(r, "campaign_units_affected", None))})
    lines = pd.DataFrame(lines)
    y = alt.Y("row:Q", title=None, scale=alt.Scale(domain=[n - 0.5, -0.5], nice=False),
              axis=alt.Axis(values=list(range(n)), labelExpr=f"{json.dumps([r['name'] for r in rows])}[datum.value]",
                            grid=False, domain=False, ticks=False, labelFontSize=13, labelColor=INK, labelLimit=200))
    x = alt.X("start:T", title=None, scale=alt.Scale(domain=[start.isoformat(), end.isoformat()]),
              axis=alt.Axis(format="%Y", tickCount="year", grid=False))
    layers = [alt.Chart(lines[~lines.dashed]).mark_rule(color=HAIRLINE, strokeWidth=1.5).encode(x=x, x2="end:T", y=y)]
    if lines.dashed.any():
        layers.append(alt.Chart(lines[lines.dashed]).mark_rule(color=MUTED, strokeWidth=1.5, strokeDash=[4, 4])
                      .encode(x=x, x2="end:T", y=y))
    status = lines[lines.status != ""]
    if len(status):
        layers.append(alt.Chart(status).mark_text(fontSize=12, color=INK_2, dy=-10).encode(
            x="mid:T", y=y, text="status:N"))
    if dots:
        layers.append(alt.Chart(pd.DataFrame(dots)).mark_circle(size=80, opacity=1, stroke="white", strokeWidth=1)
                      .encode(x="date:T", y=y,
                              color=alt.Color("car:N", scale=alt.Scale(domain=[r["name"] for r in rows],
                                                                       range=[r["color"] for r in rows]), legend=None),
                              tooltip=[alt.Tooltip("when:N", title="Date"), alt.Tooltip("parts:N", title="Parts"),
                                       alt.Tooltip("summary:N", title="Summary"),
                                       alt.Tooltip("remedy:N", title="Remedy"),
                                       alt.Tooltip("campaign:N", title="NHTSA campaign")]))
    return alt.layer(*layers).properties(height=48 * n + 30, padding={"left": 8, "right": 24})


def outlook_card_html(make, level, by_make, backtest, with_note=True):
    """The Recall outlook card: ten dots, the tier word and one sentence. For a
    make the tiers don't separate, the make note leads and the card is grey."""
    if level not in TIERS:
        return (provenance(NOT_CHECKED)
                + '<div class="aa-small" style="margin-top:4px">This car has no Recall outlook yet.</div>')
    m = by_make[(by_make.make == make) & (by_make.risk_level == level)] if len(by_make) else pd.DataFrame()
    status = m.make_tier_status.iloc[0] if len(m) else None
    note = m.make_tier_note.iloc[0] if len(m) and not is_missing(m.make_tier_note.iloc[0]) else None
    share = outlook_share(level, m.make_tier_recalled.iloc[0] if len(m) else None,
                          m.make_recalled.iloc[0] if len(m) else None, status)
    muted = status == "not_separated"
    # The same order for every car (dots, tier word, sentence, make note), so the dots line up.
    card = (f"<div>{ten_dots_html(share, muted=muted)}</div>"
            f'<div style="font-size:16px;font-weight:600;margin-top:6px;color:{MUTED if muted else INK}">'
            f"{html.escape(TIERS[level][1])} outlook</div>"
            f'<div class="aa-small" style="margin-top:4px">'
            f"{html.escape(outlook_sentence(make, level, share, status, backtest))}</div>")
    if note and with_note:
        card += make_note_html(note)
    return card


def make_note_html(note):
    """The make's note under an outlook card, in small muted text."""
    return f'<div class="aa-small aa-make-note">{html.escape(note)}</div>' if note else ""


def outlook_make_note(make, level, by_make):
    """The make note for a car's tier, or None."""
    if level not in TIERS or not len(by_make):
        return None
    m = by_make[(by_make.make == make) & (by_make.risk_level == level)]
    return m.make_tier_note.iloc[0] if len(m) and not is_missing(m.make_tier_note.iloc[0]) else None


def reasons_markdown(reasons):
    """What the "Why?" popover and the Recall outlook tab say. reasons: a list
    from split_reasons, or None when they aren't available for this scoring run."""
    from dashboard.queries import REASONS_UNAVAILABLE

    if reasons is None:
        return REASONS_UNAVAILABLE
    if reasons:
        return ("What pushed this car's outlook up, compared with the average car the model learned from:\n"
                + "\n".join(f"- {r}" for r in reasons))
    return "Nothing pushed this car's outlook up: it is at or below the average car on every input."


def reasons_caption(history_place, recalls_not_checked):
    """Only while some cars' recalls are Not checked can the reasons mention
    recalls the recall section doesn't show."""
    if not recalls_not_checked:
        return None
    return ("These come from the Recall outlook's own NHTSA recall data, which covers more cars than "
            f"{history_place}, so they can mention recalls it shows as Not checked.")


def why_popover(reasons, history_place, recalls_not_checked=False):
    """The "Why?" popover: what pushed this car's outlook up (top_reasons)."""
    with st.popover("Why?", type="tertiary"):
        st.markdown(reasons_markdown(reasons))
        caption = reasons_caption(history_place, recalls_not_checked) if reasons is not None else None
        if caption:
            st.caption(caption)


def recalls_checked_caption(total, checked):
    """About the data: 'Every car's recalls were checked.' when it's true."""
    if checked >= total:
        return "Every car's recalls were checked."
    return f"{total - checked:,} cars show recalls as Not checked."


def outlook_coverage_sentence(total, scored, unscored_names):
    """About the data: 'All 559 cars have a Recall outlook.' when it's true,
    else the counts and which cars weren't scored."""
    if scored >= total and not unscored_names:
        return f"All {total:,} cars have a Recall outlook."
    text = f"{total:,} cars ({scored:,} with a Recall outlook)."
    if 0 < len(unscored_names) <= 3:
        text += f" Not scored: the {', the '.join(unscored_names)}."
    elif unscored_names:
        text += f" Not scored: {len(unscored_names)} cars."
    return text


def recall_coverage_sentence(cov):
    """About the data: what the loaded recall data covers, computed from it."""
    cars, checked = int(cov["cars"]), int(cov["cars_checked"])
    campaigns = int(cov["campaigns"])
    if not campaigns:
        return f"No NHTSA recalls are loaded yet, so all {cars:,} cars show recalls as Not checked."
    text = (f"NHTSA recalls were looked up for {checked:,} of {cars:,} cars: {campaigns:,} campaigns, "
            f"reported {fmt_date(cov['first_report'])} to {fmt_date(cov['last_report'])}, "
            f"{int(cov['cars_with_recalls']):,} cars with at least one.")
    if checked < cars:
        text += f" The other {cars - checked:,} show recalls as Not checked, not zero."
    return text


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
.aa-table td.aa-num {{ white-space: nowrap; overflow-wrap: normal; }}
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

/* --- redesign (docs/dashboard_design.md) --------------------------------
   Only keyed containers (.st-key-*, documented by Streamlit) and our own
   aa- classes are targeted, never Streamlit's internal class names. */
.st-key-page, .st-key-footer {{ max-width: 1180px; margin-left: auto; margin-right: auto; width: 100%; }}
.st-key-footer {{ margin-top: 34px; padding-top: 12px; border-top: 1px solid {HAIRLINE}; }}
.aa-section {{ margin-top: 48px; padding-top: 12px; border-top: 1px solid {HAIRLINE};
              font-size: 12px; font-weight: 600; color: {INK_2}; letter-spacing: 0.02em;
              display: flex; align-items: center; gap: 6px; }}
.aa-icon {{ font-family: 'Material Symbols Rounded'; font-size: 16px; font-weight: 400; line-height: 1;
            font-feature-settings: 'liga'; }}
.aa-answer {{ font-size: 22px; font-weight: 600; line-height: 1.3; color: {INK}; margin: 4px 0 8px;
             font-variant-numeric: tabular-nums; }}
.aa-big {{ font-size: 28px; font-weight: 600; line-height: 1.2; font-variant-numeric: tabular-nums; }}
.aa-small {{ font-size: 12px; color: {INK_2}; font-variant-numeric: tabular-nums; }}
.aa-foot-line {{ font-size: 12px; color: {INK_2}; line-height: 1.6; font-variant-numeric: tabular-nums; }}
.aa-foot-line a {{ color: {ACCENT}; }}
.aa-eyebrow {{ font-size: 12px; color: {INK_2}; font-variant-numeric: tabular-nums; margin-bottom: 8px; }}
.aa-slogan {{ font-size: 44px; font-weight: 600; letter-spacing: -0.02em; line-height: 1.1; color: {INK};
             margin: 0 0 12px; }}
.aa-lede {{ font-size: 16px; color: {INK_2}; line-height: 1.5; margin-bottom: 20px; max-width: 34em; }}
.aa-value-title {{ font-size: 16px; font-weight: 600; color: {INK}; margin: 6px 0 2px; }}
/* Section label rows that carry an (i) popover: hairline above, like .aa-section. */
[class*="st-key-sechead_"] {{ margin-top: 48px; padding-top: 8px; border-top: 1px solid {HAIRLINE}; }}
.aa-section-inline {{ font-size: 12px; font-weight: 600; color: {INK_2}; letter-spacing: 0.02em;
                     display: flex; align-items: center; gap: 6px; }}
</style>
"""


def identity_css():
    """Visual identity (docs/dashboard_design.md): the teal band, the annotated
    car, the mint button, outlined chips, car cards and the empty state. Only
    keyed containers (.st-key-*) and our own aa- classes are targeted."""
    return f"""<style>
/* Full-width teal band right under the top navigation (Home, Car profile). */
[class*="st-key-band_"] {{
  background-color: {ACCENT}; background-image: {contour_background()}; background-size: 1200px 400px;
  width: 100vw; max-width: 100vw; margin-left: calc(50% - 50vw); margin-top: -1rem;
  padding: 40px calc(50vw - 50%) 32px; box-sizing: border-box; color: #FFFFFF; }}
[class*="st-key-band_"] .aa-eyebrow {{ color: rgba(255,255,255,0.72); }}
[class*="st-key-band_"] .aa-slogan {{ color: #FFFFFF; }}
[class*="st-key-band_"] .aa-lede {{ color: rgba(255,255,255,0.82); }}
[class*="st-key-band_"] .aa-small {{ color: rgba(255,255,255,0.72); }}
.aa-band-title {{ font-size: 28px; font-weight: 600; color: #FFFFFF; line-height: 1.2; }}
.aa-band-sub {{ font-size: 14px; color: rgba(255,255,255,0.78); margin-top: 4px; }}
.aa-band-msg {{ font-size: 13px; color: {MINT}; margin-top: 6px; }}
/* The mint primary button and outlined chips on the band. */
[class*="st-key-band_"] [class*="st-key-mint_"] button {{
  background: {MINT}; color: {MINT_INK}; border: 1px solid {MINT}; font-weight: 600; }}
[class*="st-key-band_"] [class*="st-key-mint_"] button:hover {{ background: #7BD6B7; border-color: #7BD6B7; color: {MINT_INK}; }}
[class*="st-key-band_"] [class*="st-key-chips_"] button {{
  background: transparent; color: #FFFFFF; border: 1px solid rgba(255,255,255,0.45); border-radius: 999px; }}
[class*="st-key-band_"] [class*="st-key-chips_"] button:hover {{ border-color: #FFFFFF; color: #FFFFFF; }}
/* A mint pill inside a row of chips ("+ Add a car" on Compare) stays mint. */
[class*="st-key-band_"] [class*="st-key-chips_"] [class*="st-key-mint_"] button {{
  background: {MINT}; color: {MINT_INK}; border-color: {MINT}; font-weight: 600; }}
[class*="st-key-band_"] [class*="st-key-chips_"] [class*="st-key-mint_"] button:hover {{
  background: #7BD6B7; border-color: #7BD6B7; color: {MINT_INK}; }}
/* White controls on the band (the "Your driving" popover) keep dark text. */
[class*="st-key-band_"] [class*="st-key-onwhite_"] button {{ color: {INK}; background: {SURFACE}; }}
/* The SUV drawing: an SVG image with HTML note cards on top. */
.aa-car {{ position: relative; width: 100%; aspect-ratio: 760 / 330; max-height: 360px; }}
.aa-car img {{ position: absolute; inset: 0; width: 100%; height: 100%; display: block; }}
/* Note cards on the drawing: hairline border, a slightly lighter teal, a mono label. */
.aa-car .aa-note {{ position: absolute; white-space: nowrap; line-height: 1.25; margin: 0;
  background: {BAND_CARD}; border: 1px solid {BAND_LINE}; border-radius: 6px; padding: 6px 10px; }}
.aa-note-label {{ font-family: {MONO}; color: rgba(255,255,255,0.72); font-size: 10.5px; font-weight: 500;
                 letter-spacing: 0.08em; text-transform: uppercase; }}
.aa-note-value {{ color: #FFFFFF; font-size: 15px; font-weight: 600; font-variant-numeric: tabular-nums;
                 margin-top: 2px; }}
.aa-note-in {{ opacity: 0; animation: aa-fade 0.5s ease-out forwards; }}
@keyframes aa-fade {{ to {{ opacity: 1; }} }}
@media (prefers-reduced-motion: reduce) {{ .aa-note-in {{ animation: none; opacity: 1; }} }}
.aa-car img.aa-car-plain {{ display: none; }}
@media (max-width: 640px) {{
  .aa-car {{ aspect-ratio: auto; max-height: none; display: grid; grid-template-columns: 1fr 1fr; gap: 10px 16px; }}
  .aa-car img.aa-car-full {{ display: none; }}
  .aa-car img.aa-car-plain {{ display: block; position: static; grid-column: 1 / -1; width: 100%; height: auto; }}
  .aa-car .aa-note {{ position: static; white-space: normal; }} }}
.aa-sr {{ position: absolute; width: 1px; height: 1px; overflow: hidden; clip: rect(0 0 0 0); white-space: nowrap; }}
/* Compare car cards: white, a 4px top bar in the car's color. */
[class*="st-key-carcard_"] {{ background: {SURFACE}; border: 1px solid {HAIRLINE}; border-top-width: 4px;
  border-radius: 6px; padding: 12px 14px 8px; }}
.aa-card-name {{ font-size: 15px; font-weight: 600; color: {INK}; line-height: 1.3; }}
/* Compare's icon buttons keep a text label for screen readers, hidden on screen. */
[class*="st-key-profile_btn__"] button p, [class*="st-key-remove__"] button p {{
  position: absolute; width: 1px; height: 1px; overflow: hidden; clip: rect(0 0 0 0); white-space: nowrap; }}
/* Home: the search bar on the band (white, icon, field and the Compare button in one row). */
[class*="st-key-searchbar_"] {{ background: {SURFACE}; border-radius: 8px; padding: 4px 4px 4px 12px; gap: 8px; }}
[class*="st-key-searchbar_"] .aa-icon {{ color: {INK_2}; font-size: 20px; }}
/* Compare: a compact band, the setting pills and the scoreboard cards on it. */
.st-key-band_compare {{ padding-top: 24px; padding-bottom: 28px; }}
[class*="st-key-band_"] [class*="st-key-carcard_"] .aa-small {{ color: {INK_2}; }}
[class*="st-key-band_"] [class*="st-key-carcard_"] button {{ color: {INK}; }}
[class*="st-key-band_"] [class*="st-key-carcard_"] {{ color: {INK}; }}
/* Shown only on phones, e.g. the Fuel costs key that replaces the hidden end labels. */
.aa-phone-only {{ display: none; }}
@media (max-width: 640px) {{ .aa-phone-only {{ display: block; }} }}
.aa-mono {{ font-family: {MONO}; font-size: 10.5px; font-weight: 500; letter-spacing: 0.08em;
  text-transform: uppercase; color: {INK_2}; }}
.aa-score-row {{ border-top: 1px solid {HAIRLINE}; padding: 8px 0 6px; margin-top: 8px; }}
.aa-score-big {{ font-size: 26px; font-weight: 600; line-height: 1.2; color: {INK}; font-variant-numeric: tabular-nums; }}
.aa-score-mid {{ font-size: 18px; font-weight: 600; color: {INK}; font-variant-numeric: tabular-nums; }}
.aa-make-note {{ color: {MUTED}; margin-top: 8px; }}
/* Compare: the dashed "+ Add a car" card in the next empty scoreboard slot. */
/* Same height as the car cards: the container stretches to the row (height="stretch"). */
[class*="st-key-addcard_"] {{ border: 1.5px dashed {BAND_LINE}; border-radius: 6px; justify-content: center;
  min-height: 120px; }}
[class*="st-key-addcard_"] button {{ background: transparent; border: none; color: {MINT}; font-weight: 600;
  font-size: 15px; }}
[class*="st-key-addcard_"] button:hover {{ color: #7BD6B7; background: rgba(255,255,255,0.05); }}
/* Browse cars: filters, sort and the car count in one white band above the table. */
[class*="st-key-filterband_"] {{ background: {SURFACE}; border: 1px solid {HAIRLINE}; border-radius: 6px;
  padding: 12px 16px 8px; gap: 4px; }}
/* Compare: each section in a white card, like Home's tiles. */
[class*="st-key-sectioncard_"] {{ background: {SURFACE}; border: 1px solid {HAIRLINE}; border-radius: 6px;
  padding: 18px 22px 16px; margin-top: 34px; }}  /* + Streamlit's 14px gap = 48px */
.aa-card-label {{ font-family: {MONO}; font-size: 11px; font-weight: 500; letter-spacing: 0.08em;
  text-transform: uppercase; color: {INK_2}; display: flex; align-items: center; gap: 6px; }}
.aa-answer .aa-key {{ color: {ACCENT}; }}
/* Home: the statement under the band, the key part in the accent color. */
.aa-statement {{ font-size: 32px; font-weight: 600; line-height: 1.25; letter-spacing: -0.01em; color: {INK};
  max-width: 30em; font-variant-numeric: tabular-nums; }}
.aa-statement .aa-key {{ color: {ACCENT}; }}
/* Home: three small tiles with real mini visuals. */
[class*="st-key-tile_"] {{ background: {SURFACE}; border: 1px solid {HAIRLINE}; border-radius: 6px; padding: 14px 16px; }}
.aa-tile-title {{ font-size: 12px; font-weight: 600; color: {INK_2}; letter-spacing: 0.02em; }}
.aa-tile-fact {{ font-size: 16px; font-weight: 600; color: {INK}; margin: 4px 0 8px; font-variant-numeric: tabular-nums; }}
/* Home: the trust strip, one hairline cell per source. */
.aa-trust {{ display: grid; grid-template-columns: repeat(3, 1fr); border-top: 1px solid {HAIRLINE};
  border-bottom: 1px solid {HAIRLINE}; margin-top: 34px; }}  /* + Streamlit's 14px gap = 48px */
.aa-trust-cell {{ padding: 16px 16px 16px 0; }}
.aa-trust-cell + .aa-trust-cell {{ border-left: 1px solid {HAIRLINE}; padding-left: 16px; }}
.aa-trust-name {{ font-size: 14px; font-weight: 600; color: {INK}; }}
.aa-trust-text {{ font-size: 12px; color: {INK_2}; margin-top: 4px; line-height: 1.5; font-variant-numeric: tabular-nums; }}
.aa-trust-text a {{ color: {ACCENT}; }}
@media (max-width: 640px) {{
  .aa-statement {{ font-size: 24px; }}
  .aa-trust {{ grid-template-columns: 1fr; }}
  .aa-trust-cell + .aa-trust-cell {{ border-left: none; border-top: 1px solid {HAIRLINE}; padding-left: 0; }} }}
/* One empty-state style: the mark, one sentence, an action. */
.aa-empty {{ text-align: center; margin: 32px auto 12px; max-width: 520px; }}
.aa-empty-text {{ font-size: 16px; color: {INK}; margin-top: 12px; }}
</style>"""


def inject_css():
    st.html(CSS + identity_css())


def empty_state(sentence, action_label=None, page=None, key=None):
    """No blue info boxes: the mark, one sentence and (optionally) an action."""
    st.html('<div class="aa-empty"><img src="app/static/autoatlas-mark.svg" alt="" width="40" height="40">'
            f'<div class="aa-empty-text">{html.escape(sentence)}</div></div>')
    if action_label and page:
        with st.container(horizontal=True, horizontal_alignment="center"):
            if st.button(action_label, type="primary", key=key or f"empty_{page}"):
                st.switch_page(page)


# --- shell pieces (every page) -------------------------------------------------
MAX_MILES = 40_000
GAS_MIN, GAS_MAX, GAS_STEP = -1.00, 2.00, 0.25
MILES_STEP = 1_000
MILES_OPTIONS = list(range(0, MAX_MILES + 1, MILES_STEP))
GAS_OPTIONS = [round(GAS_MIN + GAS_STEP * i, 2) for i in range(int((GAS_MAX - GAS_MIN) / GAS_STEP) + 1)]


def miles_label(miles):
    """'15,000 mi a year' (controls never show a raw 15000)."""
    return f"{int(miles):,} mi a year"


def gas_label(change):
    """'+$0.50 a gallon', '−$0.25 a gallon' or 'No change'."""
    if not change:
        return "No change"
    sign = "+" if change > 0 else "−"
    return f"{sign}${abs(change):.2f} a gallon"


def price_label(price):
    return f"${price:.2f} a gallon"


def clamp_miles(value):
    """Miles from a link: a whole number from 0 to MAX_MILES. Above the
    maximum is clamped; anything unreadable or negative is the default."""
    try:
        miles = int(float(value))
    except (TypeError, ValueError):
        return DEFAULT_MILES
    if miles < 0:
        return DEFAULT_MILES
    # Snap to the slider's 1,000-mile steps, so the control shows the number used.
    return min(int(round(miles / MILES_STEP) * MILES_STEP), MAX_MILES)


def parse_gas(value):
    """Gas price change from a link: -1.00 to +2.00 $/gal in $0.25 steps; 0 if unreadable."""
    try:
        gas = float(value)
    except (TypeError, ValueError):
        return 0.0
    if math.isnan(gas):
        return 0.0
    gas = min(max(gas, GAS_MIN), GAS_MAX)
    return round(gas / GAS_STEP) * GAS_STEP


def driving_label(region_label, miles):
    """'U.S. average · 15,000 mi a year' (the "Your driving" popover label)."""
    return f"{region_label} · {int(miles):,} mi a year"


def region_label(code, region_names):
    return "U.S. average" if code == DEFAULT_REGION else region_names.get(code, code)


def driving_popover(region_names, key_prefix="pop"):
    """The "Your driving" popover: Region and Miles per year. It reads and
    writes the same session keys as every other control (region, miles)."""
    ss = st.session_state
    w_region, w_miles = f"{key_prefix}_region", f"{key_prefix}_miles"
    ss[w_region], ss[w_miles] = ss.region, clamp_miles(ss.miles)

    def save():
        ss.region, ss.miles = ss[w_region], int(ss[w_miles])

    with st.popover(driving_label(region_label(ss.region, region_names), ss.miles),
                    icon=":material/tune:", help="Your driving: where you fill up and how far you drive"):
        st.selectbox("Region", list(region_names), key=w_region, on_change=save,
                     format_func=lambda c: region_label(c, region_names),
                     help="Gas prices come from EIA for this region.")
        st.select_slider("Miles per year", MILES_OPTIONS, key=w_miles, on_change=save, format_func=miles_label,
                         help="15,000 is EPA's assumption")


def shortlist_tray(names):
    """One slim row: a chip per shortlisted car (click to remove) and
    "Compare N cars →". Shown only when the shortlist isn't empty."""
    ss = st.session_state
    if not ss.shortlist:
        return

    def remove(vid):
        ss.shortlist = [v for v in ss.shortlist if v != vid]

    with st.container(horizontal=True, vertical_alignment="center", key="tray"):
        for vid in list(ss.shortlist):
            st.button(names.get(vid, vid), key=f"tray_remove__{vid}", icon=":material/close:",
                      on_click=remove, args=(vid,), help="Remove from the shortlist")
        n = len(ss.shortlist)
        if st.button(f"Compare {n} car{'s' if n != 1 else ''} →", type="primary", key="tray_compare"):
            st.switch_page("views/compare.py")


def footer(dates):
    """Two muted lines on every page. Dates come from queries.data_dates."""
    st.html(
        '<div class="aa-foot-line">Data: EPA · NHTSA · EIA · '
        f"Gas prices week of {fmt_date(dates['prices_to'])} · "
        f"Recalls to {fmt_date(dates['recalls_to'])} · "
        f"Complaints to {fmt_date(dates['complaints_to'])}</div>"
        '<div class="aa-foot-line">Not a safety rating. Recalls are free repairs. Check a VIN at '
        f'<a href="{NHTSA_RECALLS_URL}" target="_blank" rel="noopener">nhtsa.gov/recalls</a></div>'
    )


def section(label, icon):
    """A section label: hairline above, 12px, secondary color, Material icon."""
    st.html(f'<div class="aa-section"><span class="aa-icon" aria-hidden="true">{icon}</span>'
            f"{html.escape(label)}</div>")


def section_with_info(label, icon, key, help):
    """A section label with an (i) popover at the right. Returns the popover
    to write into: `with ui.section_with_info(...): st.write(...)`."""
    with st.container(horizontal=True, horizontal_alignment="distribute", vertical_alignment="center",
                      key=f"sechead_{key}"):
        st.html(f'<div class="aa-section-inline"><span class="aa-icon" aria-hidden="true">{icon}</span>'
                f"{html.escape(label)}</div>")
        return st.popover("", icon=":material/info:", type="tertiary", help=help)


def answer(sentence):
    """The answer sentence under a section label (the visual heading)."""
    st.html(f'<div class="aa-answer" role="heading" aria-level="2">{html.escape(sentence)}</div>')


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


# --- About the data: the Recall outlook's findings, computed --------------------
RULE_WORDS = {
    "baseline_newest_recall_or_launch": "cars that were just launched or just recalled get more recalls",
    "baseline_recent_recalls": "cars recalled most in the last 12 months get more recalls",
    "baseline_most_complaints_6m": "cars with the most complaints in the last 6 months get more recalls",
}


def outlook_findings(metrics, by_make):
    """The "What to know" bullets on About the data, from metrics.json and
    tier_track_record_by_make.csv, so no finding is typed by hand."""
    out = []
    exam_year = str(metrics["splits"]["exam"][0])[:4]

    # 1. Against the best simple rule on the exam, and year by year.
    rules = {k: v for k, v in metrics["exam_results"].items() if k.startswith("baseline_")}
    rule = max(rules, key=lambda k: rules[k]["average_precision"])
    words = RULE_WORDS.get(rule, rule)
    comp = metrics["comparisons"][f"final model vs {rule}"]
    ap_low, ap_high = comp["average_precision_diff_95ci"]
    auc_low, auc_high = comp["roc_auc_diff_95ci"]
    if ap_low > 0 and auc_low > 0:
        lead = f'**It ranked cars better than the best simple rule** ("{words}") on the {exam_year} check.'
    elif ap_high < 0 or auc_high < 0:
        lead = f'**The best simple rule ranked cars better** ("{words}") on the {exam_year} check.'
    else:
        lead = (f'**It\'s about as good as the best simple rule** ("{words}") on the {exam_year} check, '
                "not clearly better or worse.")
    years = metrics["backtest"]
    ahead = sum(
        y["results"]["model"]["average_precision"]
        >= max(v["average_precision"] for k, v in y["results"].items() if k != "model")
        for y in years)
    out.append(f"{lead} Year by year, it was ahead of that year's best rule in {ahead} of {len(years)} years.")

    # 2. By make: the notes the model wrote for makes whose tiers weren't in order.
    makes = by_make.drop_duplicates("make")
    uneven = makes[(makes.make_tier_status != "in_order") & makes.make_tier_note.notna()]
    if len(uneven):
        out.append("**It works unevenly by make.** " + " ".join(uneven.make_tier_note)
                   + " The dashboard says so next to those cars.")
    else:
        out.append("**The tiers were in order for every make.**")

    # 3. Were the tiers in order every year?
    summary = metrics["tier_summary"]
    close = summary["closest_call"]
    if not summary["in_order_every_year"]:
        upper, lower = (TIERS[t.strip()][1] for t in close["tiers"].split(" vs "))
        out.append(f"**The tiers weren't in order every year.** In {close['year']}, {upper} model-years got a "
                   f"recall less often than {lower} ones ({abs(close['gap']) * 100:.1f} points apart).")

    # 4. Scores against what really happened.
    worst = max(years, key=lambda y: abs(y["average_score"] - y["base_rate"]))
    if abs(worst["average_score"] - worst["base_rate"]) > 0.05:
        out.append(f"**The scores are not percentages:** in {worst['year']} the average score was "
                   f"{worst['average_score']:.0%} while {worst['base_rate']:.0%} of cars got a recall. So the "
                   "dashboard shows tiers and their track record instead.")

    # 5. Complaints.
    feature_set = metrics["final_model"]["feature_set"]
    if "complaints" in feature_set and "no_complaints" not in feature_set:
        out.append("**It uses complaint counts** as well as recall history.")
    else:
        help_ = metrics["comparisons"].get(f"{feature_set}_with_complaints vs {feature_set} (do complaints help?)")
        if help_ is not None and help_["roc_auc_diff"] <= 0:
            out.append(f"**Complaints didn't improve it** on the {exam_year} check, so the model doesn't use them. "
                       "They are shown separately.")
        else:
            out.append("**The model doesn't use complaints.** They are shown separately.")

    out.append("**Stress tests** checked for information from the future, late recalls, other cut points, "
               "stability and broken scores. Their results are below.")
    return out



# --- the cost race (Compare, and smaller on Home) ------------------------------------
def cost_race_chart(ids, yearly, names, short, colors, slots, height=280, right_pad=112, road=False):
    """Total fuel cost so far, Today to Year 5, one line per car, with end labels
    at least 14px apart, a gap bracket and a hover rule. Returns an Altair chart,
    or None when no car has an estimate.

    ids: cars in shortlist order. yearly: {id: yearly cost or None}. names: full
    names; short: end-label names; colors / slots: the shortlist slot of each car.
    road=True (Home): the x axis is drawn as a road along the top, with a small
    stop per year labelled Buy, Year 1 ... Year 5 in the mono font.
    """
    known = [vid for vid in ids if yearly[vid] is not None]
    if not known:
        return None
    race = cost_race({vid: yearly[vid] for vid in known})
    race["name"] = race.car.map(names)
    top = race.total.max() * 1.12
    ends = race[race.year == YEARS_HEADLINE].copy()
    ends["label_y"] = spread_labels(list(ends.total), 14 * top / height)
    ends["end_label"] = ends.car.map(short) + " " + ends.total.map(money_10)
    domain = [names[v] for v in known]
    color = alt.Color("name:N", scale=alt.Scale(domain=domain, range=[colors[v] for v in known]), legend=None)
    dash = alt.StrokeDash("name:N", scale=alt.Scale(
        domain=domain, range=[[1, 0] if slots[v] % 2 == 0 else [6, 4] for v in known]), legend=None)
    first = "Buy" if road else "Today"
    axis = dict(values=list(range(YEARS_HEADLINE + 1)), grid=False, labelOverlap=False,
                # On a narrow chart (a phone) only the first stop and Year 5 are labelled,
                # so the labels never collide and Year 5 is never dropped.
                labelExpr=f"datum.value == 0 ? '{first}' : (width < 300 && datum.value < "
                          f"{YEARS_HEADLINE} ? '' : 'Year ' + datum.value)")
    if road:
        axis.update(orient="top", domain=False, ticks=False, labelPadding=10,
                    labelFont="JetBrains Mono", labelFontSize=11, labelColor=INK_2)
    x = alt.X("year:Q", title=None, scale=alt.Scale(domain=[0, YEARS_HEADLINE], nice=False), axis=alt.Axis(**axis))
    y = alt.Y("total:Q", title=None, scale=alt.Scale(domain=[0, top], nice=False),
              axis=alt.Axis(format="$,.0f", tickCount=4 if height >= 200 else 3, domain=False, ticks=False))
    lines = alt.Chart(race).mark_line(strokeWidth=2).encode(x=x, y=y, color=color, strokeDash=dash,
                                                             detail="name:N")
    labels_layer = alt.Chart(ends).mark_text(align="left", dx=10, fontSize=12, color=INK).encode(
        x=x, y=alt.Y("label_y:Q"), text="end_label:N")
    end_dots = alt.Chart(ends).mark_circle(size=40).encode(x=x, y="total:Q", color=color)
    # Hover: a vertical rule and every car's total at that year.
    wide = race.pivot_table(index="year", columns="car", values="total").reset_index()
    tips = [alt.Tooltip("year_label:N", title="When")]
    for i, vid in enumerate(known):
        wide[f"c{i}"] = wide[vid].map(money_10)
        tips.append(alt.Tooltip(f"c{i}:N", title=names[vid]))
    wide["year_label"] = wide.year.map(lambda yv: "Today" if yv == 0 else f"After {yv} year{'s' if yv > 1 else ''}")
    hover = alt.selection_point(fields=["year"], nearest=True, on="pointerover", empty=False, clear="pointerout")
    rule = alt.Chart(wide).mark_rule(color=MUTED, strokeWidth=1).encode(
        x=x, opacity=alt.condition(hover, alt.value(1), alt.value(0)), tooltip=tips).add_params(hover)
    layers = [rule, lines, end_dots, labels_layer]
    if road:  # the road along the top, and a small stop on it for each year
        stops = pd.DataFrame({"year": list(range(YEARS_HEADLINE + 1)), "top": top})
        top_y = alt.Y("top:Q", scale=alt.Scale(domain=[0, top], nice=False))
        layers.append(alt.Chart(pd.DataFrame({"year": [0], "end": [YEARS_HEADLINE], "top": [top]}))
                      .mark_rule(color=INK_2, strokeWidth=1).encode(x=x, x2="end:Q", y=top_y))
        layers.append(alt.Chart(stops).mark_point(shape="circle", size=60, filled=True, fill=SURFACE,
                                                  stroke=INK, strokeWidth=1.5, opacity=1)
                      .encode(x=x, y=top_y))
    totals = ends.total
    if len(known) >= 2 and totals.max() - totals.min() >= 100:
        lo, hi = totals.min(), totals.max()
        bracket = pd.DataFrame({"year": [YEARS_HEADLINE], "lo": [lo], "hi": [hi], "mid": [(lo + hi) / 2],
                                "text": [f"about ${round_to_100(hi - lo):,}"]})
        layers.append(alt.Chart(bracket).mark_rule(color=INK, strokeWidth=1, xOffset=-14).encode(
            x=x, y="lo:Q", y2="hi:Q"))
        # A halo (the same text with a thick surface-colored outline, drawn first)
        # keeps the gap label readable where it crosses another car's line.
        # On a narrow chart (a phone) the label would cross the lines, so only the bracket shows;
        # the answer sentence above the chart already gives the gap.
        for halo in (True, False):
            style = {"stroke": SURFACE, "strokeWidth": 5, "strokeJoin": "round"} if halo else {}
            layers.append(alt.Chart(bracket).mark_text(align="right", dx=-20, fontSize=12, fontWeight=600,
                                                       color=INK, opacity=alt.ExprRef("width < 300 ? 0 : 1"),
                                                       **style).encode(x=x, y="mid:Q", text="text:N"))
    return alt.layer(*layers).properties(height=height,
                                         padding={"left": 8, "right": right_pad, "top": 12, "bottom": 4})


# --- Home ---------------------------------------------------------------------------
HOME_PAIR = ("BMW|X3|2021", "TOYOTA|RAV4|2021")  # the statement's two cars (a big fuel cost gap)


def short_chip(a, b):
    """'RAV4 vs CR-V' for a popular-comparison chip (the full names go in its tooltip)."""
    return f"{display_model(a.split('|')[1])} vs {display_model(b.split('|')[1])}"


def body_plural(label):
    """'Small SUV' -> 'small SUVs', 'Minivan' -> 'minivans'."""
    words = label.split()
    words[0] = words[0] if words[0].isupper() else words[0].lower()
    return " ".join(words) + "s"


def pair_names(a, b):
    """'2021 BMW X3 and Toyota RAV4' when the years match, else both full names.
    a, b: (make, model, year)."""
    if a[2] == b[2]:
        return f"{a[2]} {car_name(a[0], a[1])} and {car_name(b[0], b[1])}"
    return f"{car_name(*a)} and the {car_name(*b)}"


def home_statement(cars, yearly, bodies, years=YEARS_HEADLINE):
    """The statement under the band, as HTML, from live numbers.

    cars: [(id, make, model, year)] for the two cars; yearly: {id: yearly cost or
    None}; bodies: {id: body label}. The key part is wrapped in .aa-key.
    """
    (ia, *a), (ib, *b) = cars
    names = pair_names(tuple(a), tuple(b))
    if bodies[ia] == bodies[ib] and not bodies[ia].startswith("Body type"):
        first = f"The {html.escape(names)} are both {html.escape(body_plural(bodies[ia]))}."
    else:
        first = f"The {html.escape(names)}."
    if yearly[ia] is None or yearly[ib] is None:
        return first + " One of them has no EPA fuel data, so there's no cost to compare."
    gap = abs(yearly[ia] - yearly[ib]) * years
    if gap < 100:
        return first + f' <span class="aa-key">Over {years} years, they cost about the same to fuel.</span>'
    higher = a if yearly[ia] > yearly[ib] else b
    return (first + f" Over {years} years, the {html.escape(display_model(higher[1]))} costs "
            f'<span class="aa-key">about ${round_to_100(gap):,} more to fuel.</span>')


def gas_sparkline(history, region, height=56):
    """Regular gas in the region over the last year, as a sparkline. history:
    queries.gas_price_history. Returns (chart, latest price, latest week) or None."""
    reg = history[(history.region_code == region) & (history.product_code == "EPMR")].copy()
    if reg.empty:
        return None
    reg["week_date"] = pd.to_datetime(reg.week_date)
    last = reg.week_date.max()
    reg = reg[reg.week_date > last - pd.DateOffset(years=1)]
    price = float(reg.loc[reg.week_date == last, "price_usd_per_gal"].iloc[0])
    chart = alt.Chart(reg).mark_line(strokeWidth=1.5, color=INK).encode(
        x=alt.X("week_date:T", axis=None),
        y=alt.Y("price_usd_per_gal:Q", axis=None, scale=alt.Scale(zero=False)),
        tooltip=[alt.Tooltip("week_date:T", title="Week of", format="%b %d, %Y"),
                 alt.Tooltip("price_usd_per_gal:Q", title="$ a gallon", format="$.2f")],
    ) + alt.Chart(reg[reg.week_date == last]).mark_circle(size=30, color=INK).encode(
        x="week_date:T", y="price_usd_per_gal:Q")
    return chart.properties(height=height, padding={"left": 2, "right": 6, "top": 4, "bottom": 2}), price, last


def trust_strip_html(years, campaigns, dates, regions, link_query):
    """One hairline cell per source, each with what it provides, how fresh it is
    and a link to the page that shows it. All values are live. link_query keeps
    the region and miles (e.g. 'region=NUS&miles=15000')."""
    cells = [
        ("EPA fuel economy", f"MPG and fuel type for every trim, model years {years}.",
         "browse", "Browse cars"),
        ("NHTSA recalls and complaints",
         f"{campaigns:,} recall campaigns, reported to {fmt_date(dates['recalls_to'])}. "
         f"Owner complaints to {fmt_date(dates['complaints_to'])}.", "about", "About the data"),
        ("EIA gas prices", f"Weekly retail prices for {regions} regions, to the week of "
                           f"{fmt_date(dates['prices_to'])}.", "fuel_costs", "Fuel costs"),
    ]
    out = "".join(
        f'<div class="aa-trust-cell"><div class="aa-trust-name">{html.escape(name)}</div>'
        f'<div class="aa-trust-text">{html.escape(text)} '
        f'<a href="{html.escape(page + "?" + link_query)}" target="_self">{html.escape(label)} →</a></div></div>'
        for name, text, page, label in cells)
    return f'<div class="aa-trust">{out}</div>'


# --- Compare: the answer sentences with their key part, and the scoreboard -----------
def and_list(items, article=""):
    """['A', 'B', 'C'] -> 'A, the B and the C' (with article='the '); the caller
    puts any article before the first item."""
    items = list(items)
    if len(items) == 1:
        return items[0]
    rest = [f"{article}{x}" for x in items[1:]]
    return ", ".join([items[0]] + rest[:-1]) + f" and {rest[-1]}"


ACCENT_PATTERNS = {
    "fuel": r"about \$[\d,]+ more to fuel|about \$[\d,]+ to fuel|about the same to fuel",
    "recalls": r"\b\d[\d,]* recalls?\b",
    "complaints": r"\b\d[\d,]* reports?\b",
    "outlook": r"\b(?:Higher|Middle|Lower)\b",
}


def accent_html(text, kind):
    """The answer sentence as HTML, its key parts (ACCENT_PATTERNS[kind]) wrapped
    in .aa-key so they show in the accent color, as on Home."""
    out, last = [], 0
    for m in re.finditer(ACCENT_PATTERNS[kind], text):
        out += [html.escape(text[last:m.start()]), f'<span class="aa-key">{html.escape(m.group(0))}</span>']
        last = m.end()
    return "".join(out) + html.escape(text[last:])


def section_card_header(label, icon, key, help=None):
    """The mono label at the top of a section card (Compare, Car profile), with an
    (i) popover at the right when help is given. Returns the popover (or None)."""
    with st.container(horizontal=True, horizontal_alignment="distribute", vertical_alignment="center",
                      key=f"cardhead_{key}"):
        st.html(f'<div class="aa-card-label"><span class="aa-icon" aria-hidden="true">{icon}</span>'
                f"{html.escape(label)}</div>")
        return st.popover("", icon=":material/info:", type="tertiary", help=help) if help else None


def answer_html(text, kind):
    st.html(f'<div class="aa-answer" role="heading" aria-level="2">{accent_html(text, kind)}</div>')


def complaints_answer(cars, months=12):
    """cars: [(name, reports in the last 12 months, checked)] in shortlist order.
    Counts only; cars whose complaints weren't downloaded are named as such."""
    clauses = []
    for name, count, checked in cars:
        if not checked:
            continue
        count = 0 if is_missing(count) else int(count)
        clauses.append(f"{count:,} report{'s' if count != 1 else ''} about the {name}" if count
                       else f"no reports about the {name}")
    parts = []
    if clauses:
        parts.append(f"In the last {months} months, owners sent NHTSA {and_list(clauses)}.")
    unchecked = [name for name, _, checked in cars if not checked]
    if unchecked:
        parts.append(f"Complaints for the {and_list(unchecked, article='the ')} weren't downloaded.")
    return " ".join(parts)


def outlook_answer(cars):
    """cars: [(name, tier or None, make status, make name)] in shortlist order.
    States each car's tier; no car is called best or worst."""
    clauses, unscored = [], []
    for name, level, status, make_name in cars:
        if level not in TIERS:
            unscored.append(name)
            continue
        word = TIERS[level][1]
        clause = (f"the {name} has a {word} Recall outlook" if not clauses else f"the {name} a {word} one")
        if status == "not_separated":
            clause += f" (the tiers don't separate {make_name} cars)"
        clauses.append(clause)
    parts = []
    if clauses:
        joined = and_list(clauses)
        parts.append(joined[0].upper() + joined[1:] + ".")
    if unscored:
        verb = "has" if len(unscored) == 1 else "have"
        parts.append(f"The {and_list(unscored, article='the ')} {verb} no Recall outlook yet.")
    return " ".join(parts)


def trend_text(word, window=6):
    """'Falling over the last 6 months' (the (i) popover defines it)."""
    return f"{word} over the last {window} months"


TREND_DEFINITION = ("Rising or falling compares the owner reports of the last 6 months with the 6 months "
                    "before. Steady means the change was small.")


def scoreboard_rows_html(five, yearly, trim_range, n_trims, picked, recall_count, recalls_checked,
                         level, share, status):
    """The three rows of a Compare scoreboard card: FUEL, 5 YEARS; RECALLS;
    RECALL OUTLOOK. Unknowns read "No estimate" / "Not checked", never 0."""
    if five is None:
        fuel = (f'<div class="aa-score-big aa-muted">No estimate</div>'
                f'<div class="aa-small">No EPA fuel data for this car</div>')
    else:
        sub = (f"{money(yearly)} a year" if picked or n_trims <= 1 or trim_range is None
               else f"{money_range(*trim_range)} a year across {n_trims} trims")
        fuel = f'<div class="aa-score-big">{money_10(five)}</div><div class="aa-small">{html.escape(sub)}</div>'
    if recalls_checked:
        count = 0 if is_missing(recall_count) else int(recall_count)
        recalls = f'<div class="aa-score-mid">{count:,}</div>'
    else:
        recalls = provenance(NOT_CHECKED)
    if level in TIERS:
        muted = status == "not_separated"
        word = TIERS[level][1] + (" · Not separated" if muted else "")
        outlook = (f"<div>{ten_dots_html(share, muted=muted, size=10)}</div>"
                   f'<div class="aa-small" style="margin-top:4px;font-weight:600;color:{MUTED if muted else INK}">'
                   f"{html.escape(word)}</div>")
    else:
        outlook = provenance(NOT_CHECKED)
    rows = [("Fuel, 5 years", fuel), ("Recalls", recalls), ("Recall outlook", outlook)]
    return "".join(f'<div class="aa-score-row"><div class="aa-mono">{label}</div>{body}</div>'
                   for label, body in rows)
