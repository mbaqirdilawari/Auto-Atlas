"""Read the cleaned CSVs and link every recall and complaint to a car.

A "car" is the same unit the database uses: one EPA make + base model + model
year, e.g. 'HONDA|CR-V|2021' (src.build_db_tables). Only cars in the EPA data
are modelled, because the car features (class, versions, hybrid) come from EPA.

NHTSA names are linked to cars with the same rules the loaders use
(src.load_complaints.match_name, which builds on src.build_db_tables), so a
recall or complaint lands on the same car here as in PostgreSQL. Two small
clean-ups run first:

  * NHTSA marks some duplicate rows with a 'redundant ' prefix
    ('redundant CAMRY'); the prefix is removed.
  * data/reference/model_aliases.csv translates a few names the rules miss
    (e.g. Toyota 'SUPRA' -> EPA 'GR SUPRA'). The file is reviewed like code.

After matching, one guard: a name whose words mark a plug-in or electric
version ('RAV4 PRIME', 'Q8 E-TRON', 'A7 E') is not linked when the car's EPA
trims don't include that version (see plug_in_or_electric_word). The prefix
rules would otherwise give the RAV4 Prime's recalls to the gasoline RAV4.

Complaints are reduced to one row per car + ODI number with the same rules as
the database view autoatlas.v_complaints_dedup (earliest date, crash/fire if
any row says so, the highest injury and death counts), so the model and the
dashboard count complaints the same way.
"""

import datetime as dt
import re
from pathlib import Path

import polars as pl

from src.build_db_tables import _build_lookup, build_epa_tables
from src.load_complaints import match_name

ROOT = Path(__file__).resolve().parents[2]
PROCESSED_DIR = ROOT / "data" / "processed"
ALIASES_FILE = ROOT / "data" / "reference" / "model_aliases.csv"
ML_DIR = ROOT / "data" / "ml"

VEHICLES_FILE = PROCESSED_DIR / "vehicles_clean.csv"
RECALLS_FILE = PROCESSED_DIR / "recalls_flat.csv"
COMPLAINTS_FILE = PROCESSED_DIR / "complaints_clean.csv"
# One row per make/model/year the complaints download looked up, found or not.
COMPLAINT_LOOKUPS_FILE = PROCESSED_DIR / "complaints_lookup_status.csv"

_REDUNDANT = re.compile(r"^\s*redundant\s+", re.IGNORECASE)

# Complaints and recalls use the same NHTSA part list, but at slightly
# different levels ("SERVICE BRAKES" vs "SERVICE BRAKES, HYDRAULIC").
# The first level of the name is used, with these few groups merged.
PART_GROUPS = {
    "SERVICE BRAKES": "BRAKES",
    "SERVICE BRAKES, HYDRAULIC": "BRAKES",
    "SERVICE BRAKES, AIR": "BRAKES",
    "SERVICE BRAKES, ELECTRIC": "BRAKES",
    "PARKING BRAKE": "BRAKES",
    "ENGINE AND ENGINE COOLING": "ENGINE",
    "FUEL SYSTEM, GASOLINE": "FUEL AND PROPULSION",
    "FUEL SYSTEM, DIESEL": "FUEL AND PROPULSION",
    "FUEL SYSTEM, OTHER": "FUEL AND PROPULSION",
    "FUEL/PROPULSION SYSTEM": "FUEL AND PROPULSION",
    "HYBRID PROPULSION SYSTEM": "FUEL AND PROPULSION",
    "VISIBILITY/WIPER": "VISIBILITY",
    "ELECTRONIC STABILITY CONTROL (ESC)": "STABILITY CONTROL",
    "TRACTION CONTROL SYSTEM": "STABILITY CONTROL",
}


def part_group(component):
    """'AIR BAGS:SENSOR:FRONT' -> 'AIR BAGS'; 'SERVICE BRAKES' -> 'BRAKES'."""
    if component is None:
        return None
    top = component.split(":")[0].strip().upper()
    return PART_GROUPS.get(top, top)


# ---------------------------------------------------------------------------
# Cars
# ---------------------------------------------------------------------------
def body_type(vehicle_class):
    """Group EPA's 19 size classes into 5 body types."""
    name = (vehicle_class or "").lower()
    if "sport utility" in name:
        return "suv"
    if "pickup" in name:
        return "pickup"
    if "van" in name:
        return "van"
    if "two seater" in name:
        return "two_seater"
    return "car"


def build_cars(vehicles_clean):
    """One row per EPA car with the fixed car features."""
    cars, variants, _ = build_epa_tables(vehicles_clean)
    per_car = variants.group_by("vehicle_id").agg(
        pl.len().alias("n_variants"),
        (pl.col("powertrain").fill_null("") == "Hybrid").any().cast(pl.Int8).alias("is_hybrid"),
    )
    return (
        cars.join(per_car, left_on="car_id", right_on="vehicle_id", how="left")
        .with_columns(
            pl.col("vehicle_class")
            .map_elements(body_type, return_dtype=pl.String)
            .alias("body_type"),
            pl.col("model_year").cast(pl.Int32),
        )
        .select("car_id", "make", "model", "model_year", "body_type", "n_variants", "is_hybrid")
        .sort("car_id")
    )


# ---------------------------------------------------------------------------
# Linking NHTSA names to cars
# ---------------------------------------------------------------------------
def load_aliases(path=ALIASES_FILE):
    """{(MAKE, NHTSA MODEL): (EPA base model, ...)} from the reviewed alias file.

    A name can point to more than one car: NHTSA's "METRIS" is EPA's
    "Metris Cargo" and "Metris Passenger", so a Metris recall applies to both.
    """
    if not Path(path).exists():
        return {}
    df = pl.read_csv(path)
    out = {}
    for make, model, base in df.select("make", "nhtsa_model", "epa_base_model").iter_rows():
        key = (make.strip().upper(), model.strip().upper())
        out[key] = tuple(sorted(set(out.get(key, ())) | {base.strip()}))
    return out


def clean_nhtsa_model(make, model, aliases):
    """Remove the 'redundant ' prefix, then apply the alias file.

    Returns a tuple of names: usually one, more when an alias points to
    several cars.
    """
    name = _REDUNDANT.sub("", model).strip()
    return aliases.get((make.strip().upper(), name.upper()), (name,))


# Words that mark a plug-in hybrid or electric version of a model. NHTSA files
# these versions under the gasoline model's name plus one of these words, so
# the prefix rules would link them to the gasoline car. Compared word by word,
# upper case, after the 'redundant ' clean-up.
PLUG_IN_OR_ELECTRIC_WORDS = {
    "PRIME",         # Toyota RAV4 Prime, Prius Prime
    "PLUG-IN",       # 'RAV4 PLUG-IN HYBRID', 'NX PLUG-IN HYBRID'
    "PHEV",          # 'Q5 E PHEV'
    "E-HYBRID",      # Porsche 'CAYENNE E-HYBRID', 'PANAMERA 4 E-HYBRID'
    "HYB",           # Porsche's cut-off 'CAYENNE TURBO S HYB COUPE' (an E-Hybrid)
    "E-TRON",        # Audi 'Q8 E-TRON', 'RS E-TRON GT'
    "ETRON",
    "ELECTRIC",      # Porsche 'MACAN ELECTRIC'
    "EV",            # 'CR-V FUEL CELL EV'
    "IPERFORMANCE",  # BMW '530E IPERFORMANCE'
}
# A word ending in digits + E is a BMW / Mercedes plug-in ('330E', 'XDRIVE45E').
_PLUG_IN_CODE = re.compile(r"^[A-Z]*\d+E$")


def plug_in_or_electric_word(name):
    """The first word of an NHTSA name that marks a plug-in or electric
    version, or None.

    A standalone 'E' counts unless it starts the name or is followed by a
    number: 'A7 E', 'Q5 E PHEV' and 'AMG GT 63 S E COUPE' are plug-ins, while
    'E 350' and 'AMG E 53' are the gasoline E-Class.
    """
    words = _REDUNDANT.sub("", name).strip().upper().split()
    for i, word in enumerate(words):
        if word in PLUG_IN_OR_ELECTRIC_WORDS or _PLUG_IN_CODE.match(word):
            return word
        if word == "E" and i > 0:
            following = words[i + 1] if i + 1 < len(words) else ""
            if not following[:1].isdigit():
                return word
    return None


def epa_trim_words(vehicles_clean):
    """{car_id: set of upper-case words in its EPA trim names}."""
    base_col = "base_model" if "base_model" in vehicles_clean.columns else "model"
    words = {}
    for make, model, base, year in (
        vehicles_clean.select("make", "model", base_col, "year").unique().iter_rows()
    ):
        car_id = f"{make.strip().upper()}|{base.strip().upper()}|{year}"
        words.setdefault(car_id, set()).update(model.upper().split())
    return words


def is_other_version(name, car_id, trim_words):
    """True when the name marks a plug-in or electric version that none of the
    car's EPA trims has, so its recalls and complaints don't belong to the car."""
    word = plug_in_or_electric_word(name)
    return word is not None and word not in trim_words.get(car_id, set())


def link_names(events, vehicles_clean, car_ids, aliases):
    """Add car_id (null when no car fits) to each distinct NHTSA name.

    Returns one row per (make, model, year) and car, with the rule used. A
    name gets more than one row only when the alias file points it to
    several cars. A plug-in or electric version of a gasoline car is left
    unlinked (is_other_version).
    """
    base_names, trim_keys = _build_lookup(vehicles_clean)
    trim_words = epa_trim_words(vehicles_clean)
    rows = []
    for make, model, year in events.select("make", "model", "year").unique().iter_rows():
        for cleaned in clean_nhtsa_model(make, model, aliases):
            car_id, rule = match_name(make, cleaned, year, base_names, trim_keys, car_ids)
            if car_id and is_other_version(cleaned, car_id, trim_words):
                car_id, rule = None, None
            if car_id and cleaned != model:
                rule = f"{rule}_after_cleanup"
            rows.append(
                {"make": make, "model": model, "year": year, "car_id": car_id, "rule": rule}
            )
    schema = {
        "make": pl.String,
        "model": pl.String,
        "year": pl.Int64,
        "car_id": pl.String,
        "rule": pl.String,
    }
    return pl.DataFrame(rows, schema=schema).unique().sort(["make", "model", "year", "car_id"], nulls_last=True)


# ---------------------------------------------------------------------------
# Events per car
# ---------------------------------------------------------------------------
def recall_events(recalls, names):
    """One row per car + campaign, with its report date and who started it.

    started_by is 'NHTSA' when NHTSA's investigators influenced the recall
    (INFLUENCED_BY = ODI or OVSC) and 'MFR' when the manufacturer started it.
    """
    if "influenced_by" not in recalls.columns:
        recalls = recalls.with_columns(pl.lit(None, dtype=pl.String).alias("influenced_by"))
    return (
        recalls.join(names.select("make", "model", "year", "car_id"), on=["make", "model", "year"])
        .filter(pl.col("car_id").is_not_null())
        .group_by("car_id", "campaign_number")
        .agg(
            pl.col("report_date").min(),
            pl.col("influenced_by").drop_nulls().first(),
        )
        .with_columns(
            pl.when(pl.col("influenced_by").is_in(["ODI", "OVSC"]))
            .then(pl.lit("NHTSA"))
            .otherwise(pl.lit("MFR"))
            .alias("started_by")
        )
        .drop("influenced_by")
        .sort(["car_id", "report_date", "campaign_number"])
    )


def recall_parts(recalls, names):
    """One row per car + campaign + part group (for the part-match check)."""
    return (
        recalls.join(names.select("make", "model", "year", "car_id"), on=["make", "model", "year"])
        .filter(pl.col("car_id").is_not_null() & pl.col("component").is_not_null())
        .with_columns(pl.col("component").map_elements(part_group, return_dtype=pl.String).alias("part"))
        .group_by("car_id", "campaign_number", "part")
        .agg(pl.col("report_date").min())
        .sort(["car_id", "report_date", "campaign_number", "part"])
    )


def complaint_events(complaints, names):
    """Complaints de-duplicated like autoatlas.v_complaints_dedup.

    Returns (complaints, components):
      complaints  one row per car + ODI number
      components  one row per car + ODI number + component, for the
                  "how many parts" and "share of the top part" features
    """
    linked = complaints.join(
        names.select("make", "model", "year", "car_id"), on=["make", "model", "year"]
    ).filter(pl.col("car_id").is_not_null() & pl.col("received_date").is_not_null())

    per_complaint = (
        linked.group_by("car_id", "odi_number")
        .agg(
            pl.col("received_date").min(),
            pl.col("crash").any(),
            pl.col("fire").any(),
            pl.col("injuries").max(),
            pl.col("deaths").max(),
        )
        .sort(["car_id", "received_date", "odi_number"])
    )
    components = (
        linked.filter(pl.col("component").is_not_null())
        .select("car_id", "odi_number", "component")
        .unique()
        .join(per_complaint.select("car_id", "odi_number", "received_date"), on=["car_id", "odi_number"])
        .sort(["car_id", "received_date", "odi_number", "component"])
    )
    return per_complaint, components


# ---------------------------------------------------------------------------
# Everything together
# ---------------------------------------------------------------------------
def load_inputs(
    vehicles_file=VEHICLES_FILE,
    recalls_file=RECALLS_FILE,
    complaints_file=COMPLAINTS_FILE,
    aliases_file=ALIASES_FILE,
    complaint_lookups_file=COMPLAINT_LOOKUPS_FILE,
):
    """Read the CSVs and return a dict of DataFrames plus the data end date.

    data_end is the last date BOTH event sources cover. Labels are only
    built for cutoffs whose 12 months ahead end on or before it.
    """
    vehicles_clean = pl.read_csv(vehicles_file)
    recalls = pl.read_csv(recalls_file, try_parse_dates=True).with_columns(
        pl.col("report_date").cast(pl.Date)
    )
    complaints = pl.read_csv(complaints_file, try_parse_dates=True).with_columns(
        pl.col("received_date").cast(pl.Date)
    )

    cars = build_cars(vehicles_clean)
    car_ids = set(cars["car_id"].to_list())
    aliases = load_aliases(aliases_file)

    recall_names = link_names(recalls, vehicles_clean, car_ids, aliases)
    complaint_names = link_names(complaints, vehicles_clean, car_ids, aliases)
    complaints_dedup, components = complaint_events(complaints, complaint_names)

    data_end = min(recalls["report_date"].max(), complaints["received_date"].max())
    checked = complaints_checked(complaints_dedup, vehicles_clean, car_ids, aliases, complaint_lookups_file)
    return {
        "cars": cars,
        "recalls": recall_events(recalls, recall_names),
        "recall_parts": recall_parts(recalls, recall_names),
        "complaints": complaints_dedup,
        "components": components,
        "recall_names": recall_names,
        "complaint_names": complaint_names,
        "complaints_checked": checked,
        "data_end": data_end,
    }


def complaints_checked(complaints, vehicles_clean, car_ids, aliases, lookups_file=COMPLAINT_LOOKUPS_FILE):
    """The cars whose complaints were downloaded (found or not).

    A car with no complaints is "checked" only if the download looked up one
    of its NHTSA names. The download used a fixed list of names, so some cars
    were never looked up: for those, 0 complaints means "not checked", not
    "no complaints".
    """
    checked = set(complaints["car_id"].unique().to_list())
    if Path(lookups_file).exists():
        lookups = pl.read_csv(lookups_file).select("make", "model", "year")
        names = link_names(lookups, vehicles_clean, car_ids, aliases)
        checked |= set(names["car_id"].drop_nulls().to_list())
    return checked


def link_report(inputs, recalls_file=RECALLS_FILE, complaints_file=COMPLAINTS_FILE):
    """How much of each source reached a car, for the console and the report."""
    recalls = pl.read_csv(recalls_file)
    complaints = pl.read_csv(complaints_file)

    def share(events, names, key):
        joined = events.join(names, on=["make", "model", "year"])
        linked = joined.filter(pl.col("car_id").is_not_null())[key].n_unique()
        return linked, events[key].n_unique()

    r_linked, r_total = share(recalls, inputs["recall_names"], "campaign_number")
    c_linked, c_total = share(complaints, inputs["complaint_names"], "odi_number")
    return {
        "cars": inputs["cars"].height,
        "recall_campaigns_linked": r_linked,
        "recall_campaigns_total": r_total,
        "complaints_linked": c_linked,
        "complaints_total": c_total,
        "cars_with_a_recall": inputs["recalls"]["car_id"].n_unique(),
        "cars_with_a_complaint": inputs["complaints"]["car_id"].n_unique(),
        "data_end": str(inputs["data_end"]),
    }


def write_unmatched_names(inputs, folder=ML_DIR):
    """Save NHTSA names that matched no EPA car, for review (aliases or scope)."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    unmatched = pl.concat(
        [
            inputs["recall_names"].filter(pl.col("car_id").is_null()).with_columns(pl.lit("recalls").alias("source")),
            inputs["complaint_names"].filter(pl.col("car_id").is_null()).with_columns(pl.lit("complaints").alias("source")),
        ]
    ).select("source", "make", "model", "year")
    path = folder / "unmatched_nhtsa_names.csv"
    unmatched.write_csv(path)
    return path


def months_between(start, end):
    """Whole and fractional months from start to end (dates)."""
    return (end - start).days / 30.4375


def sales_start(model_year):
    """Approximate date a model year goes on sale: July 1 of the year before."""
    return dt.date(model_year - 1, 7, 1)
