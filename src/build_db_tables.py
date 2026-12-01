"""Reshape the cleaned CSVs into the tables defined in sql/01_schema.sql.

Everything here is plain Polars: DataFrames in, DataFrames out, no database.
That keeps the logic testable without PostgreSQL. src/load_postgres.py does
the actual inserts.

The main idea is the "car": one row per make + model + year, e.g.
'TOYOTA|RAV4|2021'. EPA lists every trim separately ("RAV4 AWD LE",
"RAV4 Hybrid AWD"), so the trims are grouped under EPA's own baseModel. NHTSA
spells models its own way ("330I" in one year, "3 SERIES" in another), so
each NHTSA name is translated to a car and the translation is kept in
vehicle_name_map.

Recalls come from recalls_flat.csv (NHTSA's bulk recall file, see
src.ingest_nhtsa_recalls_flat). Its names are linked to cars by Recall
Radar's own linking (src.ml.data.link_names), so the database and the model
count the same recalls for every car.
"""

from pathlib import Path

import polars as pl

from src.build_model_mapping import normalize_model

PROCESSED_DIR = Path(__file__).resolve().parent.parent / "data" / "processed"

# EIA area codes, read from the "Sourcekey" row of the EIA workbook
# (for example EMM_EPMR_PTE_NUS_DPG is U.S. regular gasoline).
EIA_REGION_CODES = {
    "U.S.": "NUS",
    "East Coast": "R10",
    "New England (PADD 1A)": "R1X",
    "Central Atlantic (PADD 1B)": "R1Y",
    "Lower Atlantic (PADD 1C)": "R1Z",
    "Midwest": "R20",
    "Gulf Coast": "R30",
    "Rocky Mountain": "R40",
    "West Coast": "R50",
    "California": "SCA",
    "Colorado": "SCO",
    "Florida": "SFL",
    "Massachusetts": "SMA",
    "Minnesota": "SMN",
    "New York": "SNY",
    "Ohio": "SOH",
    "Texas": "STX",
    "Washington": "SWA",
    "Boston, MA": "YBOS",
    "Chicago": "YORD",
    "Cleveland, OH": "YCLE",
    "Denver": "YDEN",
    "Houston": "Y44HO",
    "Los Angeles": "Y05LA",
    "Miami, FL": "YMIA",
    "New York City": "Y35NY",
    "San Francisco": "Y05SF",
    "Seattle, WA": "Y48SE",
}

# fuel_grade in gas_prices_clean.csv -> (EIA product code, product name).
# The product names match epa_fuel_type in autoatlas.fuel_product_map.
EIA_PRODUCTS = {
    "Regular": ("EPMR", "Regular Gasoline"),
    "Premium": ("EPMP", "Premium Gasoline"),
}

# How sure we are about each way of translating an NHTSA name to a car.
CONFIDENCE = {"base_model": 1.0, "trim_prefix": 0.9, "base_prefix": 0.8}


def make_vehicle_id(make, model, year):
    """Build the text key the schema expects, e.g. 'HONDA|CR-V|2019'."""
    return f"{make.strip().upper()}|{model.strip().upper()}|{year}"


def _tokens(name):
    """Split a model name into normalized words: 'RX 350 L' -> ['RX', '350', 'L']."""
    return [t for t in (normalize_model(word) for word in name.split()) if t]


# ---------------------------------------------------------------------------
# EPA: cars and their variants
# ---------------------------------------------------------------------------
def build_epa_tables(vehicles_clean):
    """Return (cars, epa_variants, epa_name_map) from vehicles_clean.csv."""
    df = vehicles_clean
    if "base_model" not in df.columns:
        # Older file without EPA's baseModel: every trim becomes its own car.
        df = df.with_columns(pl.col("model").alias("base_model"))

    df = df.with_columns(
        pl.col("make").str.strip_chars().str.to_uppercase().alias("make_u"),
        pl.col("base_model").str.strip_chars().str.to_uppercase().alias("model_u"),
    ).with_columns(
        pl.format("{}|{}|{}", "make_u", "model_u", "year").alias("car_id"),
    )

    optional = [
        "engine_displ_l",
        "cylinders",
        "transmission",
        "drive",
        "powertrain",
        "vehicle_class",
        "epa_annual_fuel_cost",
    ]
    for name in optional:
        if name not in df.columns:
            df = df.with_columns(pl.lit(None).alias(name))

    cars = df.group_by("car_id").agg(
        pl.col("make_u").first().alias("make"),
        pl.col("model_u").first().alias("model"),
        pl.col("year").first().alias("model_year"),
        # most common EPA class among the car's variants
        pl.col("vehicle_class").drop_nulls().mode().sort().first(),
    )

    epa_variants = df.select(
        pl.col("vehicle_id").alias("epa_id"),
        pl.col("car_id").alias("vehicle_id"),
        "base_model",
        "engine_displ_l",
        "cylinders",
        "transmission",
        "drive",
        "fuel_type",
        "powertrain",
        "vehicle_class",
        "city_mpg",
        "highway_mpg",
        "combined_mpg",
        "epa_annual_fuel_cost",
    )

    # How EPA spelled each trim, and which car it belongs to.
    epa_name_map = (
        df.select(
            pl.lit("EPA").alias("source"),
            pl.col("make").alias("source_make"),
            pl.col("model").alias("source_model"),
            pl.col("year").alias("model_year"),
            pl.col("car_id").alias("vehicle_id"),
            pl.when(pl.col("model").str.to_uppercase() == pl.col("model_u"))
            .then(pl.lit("exact"))
            .otherwise(pl.lit("cleaned_exact"))
            .alias("match_method"),
            pl.lit(1.0).alias("confidence"),
        )
        .unique(subset=["source", "source_make", "source_model", "model_year"])
        .sort(["source_make", "source_model", "model_year"])
    )

    return cars, epa_variants, epa_name_map


# ---------------------------------------------------------------------------
# NHTSA: translate each NHTSA model name to a car
# ---------------------------------------------------------------------------
def _build_lookup(vehicles_clean):
    """Index the EPA cars so an NHTSA name can be looked up quickly.

    Returns two dictionaries keyed by (MAKE, year):
      base_names:  {normalized base model: car_id}
      trim_keys:   {normalized trim prefix: set of car_ids}
    """
    base_names, trim_keys = {}, {}
    cars, _, _ = build_epa_tables(vehicles_clean)
    for car_id, make, model, year, _ in cars.iter_rows():
        base_names.setdefault((make, year), {})["".join(_tokens(model))] = car_id

    df = vehicles_clean
    base_col = "base_model" if "base_model" in df.columns else "model"
    for make, model, base, year in (
        df.select("make", "model", base_col, "year").unique().iter_rows()
    ):
        car_id = make_vehicle_id(make, base, year)
        words = _tokens(model)
        keys = trim_keys.setdefault((make.strip().upper(), year), {})
        for n in range(1, len(words) + 1):
            keys.setdefault("".join(words[:n]), set()).add(car_id)

    return base_names, trim_keys


def resolve_nhtsa_name(make, model, year, base_names, trim_keys):
    """Find the car an NHTSA model name refers to.

    Tried in order, most certain first:
      1. base_model:  the name is the car's base model ('3 SERIES', 'RAV4').
      2. trim_prefix: the name is the start of exactly one car's trim names
                      ('330I' -> '330i xDrive' -> 3 SERIES).
      3. base_prefix: the name starts with a base model, plus a body style
                      or similar ('GLC-CLASS COUPE' -> GLC-CLASS).
    Whole words are compared, so 'M3' never matches 'M340i'.

    Returns (car_id, rule), or (None, None) when no car fits.
    """
    key = (make.strip().upper(), year)
    words = _tokens(model)
    name = "".join(words)
    bases = base_names.get(key, {})

    if name in bases:
        return bases[name], "base_model"

    candidates = trim_keys.get(key, {}).get(name, set())
    if len(candidates) == 1:
        return next(iter(candidates)), "trim_prefix"

    for n in range(len(words) - 1, 0, -1):  # longest base model first
        prefix = "".join(words[:n])
        if prefix in bases:
            return bases[prefix], "base_prefix"

    return None, None


def link_nhtsa_names(events, vehicles_clean, car_ids):
    """One row per NHTSA (make, model, year) in events, with its car.

    Recall Radar's own linking (src.ml.data.link_names) plus an 'alias' flag
    for names the alias file translated. Used by the recall loader and the
    complaints loader, so the database links every NHTSA name the way the
    model does. vehicle_id is null for a name that fits no car.
    """
    # Imported here: src.ml.data itself imports from this module.
    from src.ml.data import _REDUNDANT, link_names, load_aliases

    aliases = load_aliases()
    names = link_names(events, vehicles_clean, set(car_ids), aliases)

    def used_alias(make, model):
        cleaned = _REDUNDANT.sub("", model).strip().upper()
        return (make.strip().upper(), cleaned) in aliases

    return names.rename({"car_id": "vehicle_id"}).with_columns(
        pl.struct("make", "model")
        .map_elements(lambda r: used_alias(r["make"], r["model"]), return_dtype=pl.Boolean)
        .alias("alias")
    )


def build_nhtsa_names(recalls, vehicles_clean):
    """One row per NHTSA (make, model, year) in the recall file, with its car.

    The names are linked exactly the way Recall Radar links them
    (src.ml.data.link_names: the 'redundant ' clean-up, the reviewed alias
    file data/reference/model_aliases.csv, then src.load_complaints.match_name),
    so every car's recall count in the database equals the count the model
    uses. vehicle_id is null for a name that fits no EPA car; those names are
    quarantined by the loader, not given a car of their own.

    A name gets two rows only when the alias file points it to two cars
    (NHTSA's 'METRIS' is EPA's Metris Cargo and Metris Passenger).
    """
    cars, _, _ = build_epa_tables(vehicles_clean)
    return link_nhtsa_names(recalls, vehicles_clean, cars["car_id"].to_list())


def _match_method(rule, alias):
    if alias:
        return "alias"
    return "exact" if rule in ("base_model", "nhtsa_name") else "cleaned_exact"


def _confidence(rule, alias):
    if alias:
        return 1.0  # the alias file is reviewed by hand
    base_rule = rule.removesuffix("_after_cleanup").removesuffix("_without_make")
    return CONFIDENCE.get(base_rule, 1.0)


# ---------------------------------------------------------------------------
# All vehicle and recall tables together
# ---------------------------------------------------------------------------
def build_vehicle_and_recall_tables(vehicles_clean, recalls):
    """Return (tables, unmatched_names).

    tables is a dict of DataFrames, one per database table. recalls is
    recalls_flat.csv: NHTSA's bulk recall file for every make and model year
    in the EPA data, so every car's recalls were looked up (in_nhtsa = TRUE)
    and a car with no rows has 0 recalls, not "unknown".

    unmatched_names has one row per NHTSA name that fits no car, with how
    many recall rows it had; the loader puts them in quarantine_rows.
    """
    from src.ingest_nhtsa_recalls_flat import scope_from_vehicles

    cars, epa_variants, epa_name_map = build_epa_tables(vehicles_clean)
    nhtsa_names = build_nhtsa_names(recalls, vehicles_clean)
    linked_names = nhtsa_names.filter(pl.col("vehicle_id").is_not_null())

    # The bulk file was cut to these makes and years (src.ingest_nhtsa_recalls_flat),
    # so a car inside them was checked. A car outside them would stay unknown.
    makes, first_year, last_year = scope_from_vehicles(vehicles_clean)
    vehicles = (
        cars.with_columns(
            pl.lit(True).alias("in_epa"),
            (
                pl.col("make").is_in(list(makes))
                & pl.col("model_year").is_between(first_year, last_year)
            ).alias("in_nhtsa"),
        )
        .select(
            pl.col("car_id").alias("vehicle_id"),
            "make",
            "model",
            "model_year",
            "vehicle_class",
            "in_epa",
            "in_nhtsa",
        )
        .sort("vehicle_id")
    )

    # The map's key is the NHTSA name, so a name the alias file points to two
    # cars keeps one row here (the first car). Both cars get its recalls in
    # recall_vehicles.
    nhtsa_name_map = (
        linked_names.sort(["make", "model", "year", "vehicle_id"])
        .unique(subset=["make", "model", "year"], keep="first", maintain_order=True)
        .select(
            pl.lit("NHTSA_RECALLS").alias("source"),
            pl.col("make").alias("source_make"),
            pl.col("model").alias("source_model"),
            pl.col("year").alias("model_year"),
            "vehicle_id",
            pl.struct("rule", "alias")
            .map_elements(lambda r: _match_method(r["rule"], r["alias"]), return_dtype=pl.String)
            .alias("match_method"),
            pl.struct("rule", "alias")
            .map_elements(lambda r: _confidence(r["rule"], r["alias"]), return_dtype=pl.Float64)
            .alias("confidence"),
        )
    )

    # Link table: one recall x one car x one component
    recall_vehicles = (
        recalls.join(
            linked_names.select("make", "model", "year", "vehicle_id"),
            on=["make", "model", "year"],
            how="inner",
        )
        .select("campaign_number", "vehicle_id", "component")
        .unique()
        .sort(["campaign_number", "vehicle_id", "component"])
    )

    # One row per campaign that reached at least one car. The campaign fields
    # are identical on every row of a campaign. vehicles_affected (POTAFF) is
    # the campaign-wide total across all models.
    linked_campaigns = recall_vehicles["campaign_number"].unique().implode()
    recalls_table = (
        recalls.filter(pl.col("campaign_number").is_in(linked_campaigns))
        .sort(["campaign_number", "make", "model", "year"])
        .group_by("campaign_number", maintain_order=True)
        .agg(
            pl.col("report_date").first(),
            pl.col("vehicles_affected").first(),
            pl.col("influenced_by").first(),
            pl.col("summary").first(),
            pl.col("consequence").first(),
            pl.col("remedy").first(),
        )
        .with_columns(
            pl.col("report_date").cast(pl.String).str.to_date(),
            pl.col("vehicles_affected").cast(pl.Int64),
        )
    )

    unmatched_names = (
        recalls.join(
            nhtsa_names.filter(pl.col("vehicle_id").is_null()).select("make", "model", "year"),
            on=["make", "model", "year"],
            how="inner",
        )
        .group_by("make", "model", "year")
        .agg(pl.len().alias("recall_rows"))
        .sort(["make", "model", "year"])
    )

    tables = {
        "vehicles": vehicles,
        "vehicle_name_map": pl.concat(
            [epa_name_map, nhtsa_name_map], how="vertical_relaxed"
        ),
        "epa_variants": epa_variants,
        "recalls": recalls_table,
        "recall_vehicles": recall_vehicles,
    }
    return tables, unmatched_names


# ---------------------------------------------------------------------------
# EIA: gas prices
# ---------------------------------------------------------------------------
def build_gas_prices(gas_prices_clean):
    """Return (gas_prices, rejected). Rows with a region or grade we have no
    code for go to `rejected`; they are never silently dropped."""
    products = pl.DataFrame(
        [
            {"fuel_grade": grade, "product_code": code, "product_name": name}
            for grade, (code, name) in EIA_PRODUCTS.items()
        ]
    )
    regions = pl.DataFrame(
        [
            {"region": name, "region_code": code}
            for name, code in EIA_REGION_CODES.items()
        ]
    )

    df = gas_prices_clean.join(regions, on="region", how="left").join(
        products, on="fuel_grade", how="left"
    )

    known = pl.col("region_code").is_not_null() & pl.col("product_code").is_not_null()
    rejected = df.filter(~known).select(gas_prices_clean.columns)

    gas_prices = df.filter(known).select(
        pl.col("date").cast(pl.String).str.to_date().alias("week_date"),
        "region_code",
        pl.col("region").alias("region_name"),
        "product_code",
        "product_name",
        pl.col("price_per_gallon").round(3).alias("price_usd_per_gal"),
    )
    return gas_prices, rejected


# ---------------------------------------------------------------------------
# Read the CSVs and build everything
# ---------------------------------------------------------------------------
def build_all(processed_dir=PROCESSED_DIR):
    """Read data/processed/ and return (tables, rejected_gas_rows, unmatched_recall_names)."""
    processed_dir = Path(processed_dir)
    vehicles_clean = pl.read_csv(processed_dir / "vehicles_clean.csv")
    recalls = pl.read_csv(processed_dir / "recalls_flat.csv")
    gas_prices_clean = pl.read_csv(processed_dir / "gas_prices_clean.csv")

    tables, unmatched = build_vehicle_and_recall_tables(vehicles_clean, recalls)
    tables["gas_prices"], rejected = build_gas_prices(gas_prices_clean)
    return tables, rejected, unmatched
