# AutoAtlas database (PostgreSQL)

Owners: Annemarie + Luel · v0.4 · updated Dec 1, 2026

## Files
| File | What it does |
|---|---|
| `sql/ERD.md` | Up-to-date ERD diagram (Mermaid, which GitHub renders) |
| `sql/00_reset.sql` | **Development only.** Deletes the whole `autoatlas` schema. Never run from Prefect. |
| `sql/01_schema.sql` | Creates the tables, keys, constraints and indexes. Safe to re-run, never deletes data, and runs as one transaction. |
| `sql/02_queries.sql` | Views and functions for fuel cost, recalls, complaints, comparison and data quality. Safe to re-run, and runs as one transaction: if anything fails, the old versions stay. It never uses CASCADE, so if you build a view on top of these, the rebuild stops with an error instead of deleting your view. Drop your view first, then re-create it afterwards. |
| `src/build_db_tables.py` | Reshapes the cleaned CSVs in `data/processed/` into these tables (plain Polars, no database needed) |
| `src/load_postgres.py` | Loads those tables into PostgreSQL. Safe to re-run. |
| `tests/test_load.py` | Tests for the two files above, including one end-to-end run: CSV → PostgreSQL → `compare_vehicles` |
| `sql/validation_checks.sql` | Read-only checks on the loaded real data; results are in `VALIDATION.md` |
| `tests/sample_data.sql` | Made-up rows, each one built to test one rule (not real data) |
| `tests/test_db.sql` | 35 automated SQL assertions. Any failure stops the run with an error. |
| `tests/run_tests.sh` | Full test run: reset → build → load → re-run check (setup must keep the data) → the 35 assertions |

## Run
```bash
# Set up or update the real database (keeps existing data)
psql "$DATABASE_URL" -v ON_ERROR_STOP=1 -f sql/01_schema.sql -f sql/02_queries.sql

# Load the cleaned CSVs (add --init to create or update the schema first)
DATABASE_URL=postgresql://user:pass@localhost:5432/autoatlas python -m src.load_postgres --init

# Run the tests (EMPTY test database only; this deletes the schema first)
DATABASE_URL=postgresql://user:pass@localhost:5432/autoatlas_test tests/run_tests.sh
TEST_DATABASE_URL=postgresql://user:pass@localhost:5432/autoatlas_test python -m pytest tests/ -v
```
GitHub Actions (`.github/workflows/ci.yml`) runs both test commands against a Postgres 16 container on every pull request and every push to `main`. Without `TEST_DATABASE_URL`, pytest skips the end-to-end test and runs the rest.

## How the CSVs become tables (`src/load_postgres.py`)
| Table | Built from | How |
|---|---|---|
| `vehicles` | `vehicles_clean.csv` | One car per make + EPA `baseModel` + year, so "RAV4 AWD LE" and "RAV4 Hybrid AWD" are both `TOYOTA|RAV4|2021`. 2,390 EPA configurations become 559 cars. |
| `epa_variants` | `vehicles_clean.csv` | One row per EPA configuration, pointing at its car. `epa_id` is the EPA `id`. |
| `vehicle_name_map` | all sources | How each source spelled a car. NHTSA recall and complaint names are linked with the same function Recall Radar uses (`link_names` in `src/ml/data.py`): a clean-up step, the reviewed alias file `data/reference/model_aliases.csv`, then matching by base model (`3 SERIES`) or by the start of exactly one car's trim names (`330I` → "330i xDrive" → 3 Series). Whole words are compared, so `M3` never matches `M340i`. Plug-in and electric versions ("RAV4 PRIME", "Q8 E-TRON") are not linked to the gasoline car. Names that fit no car go to `quarantine_rows`. |
| `recalls` | `recalls_flat.csv` | One row per campaign, from NHTSA's bulk recall file, including campaign size (`vehicles_affected`) and who started it (`influenced_by`). |
| `recall_vehicles` | `recalls_flat.csv` | One row per campaign, car and component. |
| `complaints` | `complaints_clean.csv` | Loaded by `src/load_complaints.py`: one row per complaint record, linked with the same name matching. |
| `recall_risk_scores` | Recall Radar | Written by `src/ml/score.py --to-db`. |
| `gas_prices` | `gas_prices_clean.csv` | Region names and grades become EIA codes (`U.S.` → `NUS`, `Regular` → `EPMR`). The codes were read from the series keys in the EIA workbook. |

- **`in_nhtsa` means "the recall lookup was run for this car"**, whether or not it returned anything. `compare_vehicles` returns it as `recalls_checked`. When it is FALSE, a `recall_count` of 0 means "unknown", not "no recalls". Since the switch to the bulk recall file, all 559 cars are checked.
- **The load is one transaction and is safe to re-run.** Rows are upserted on their primary keys. `epa_variants`, `vehicle_name_map` and `recall_vehicles` are full snapshots, so rows that are no longer in the CSVs are removed. `vehicles` and `gas_prices` are only added to or updated.
- **Every run is logged** in `pipeline_runs`. Price rows with a region or grade that has no EIA code, and recall or complaint names that fit no car, go to `quarantine_rows` and are never dropped silently.
- **Known limit:** EPA's `baseModel` is sometimes broad. BMW M2, M3 and M5 share the base model `M`, and Audi RS 3 to RS 7 share `RS`.

## Load order (for the Prefect flow)
1. `vehicles` (`fuel_product_map` is filled in by the schema script)
2. `vehicle_name_map`, `epa_variants`, `recalls`, `complaints`, `gas_prices`
3. `recall_vehicles`, `recall_risk_scores`

## What the database expects from the cleaning step (Nada)
- `vehicle_id = MAKE|MODEL|YEAR`, uppercase and trimmed. Names can't be empty or contain `|`, and the database rejects IDs that don't match their parts. Every loader should use the same cleaning function and the same `aliases.csv`, because correcting a canonical name later changes the ID.
- NHTSA `Y`/`N` flags become booleans, and `YYYYMMDD` strings become `DATE`.
- EPA writes `0` when a value doesn't apply (for example `combA08`, `combE` or `combinedUF` on an ordinary gasoline car). Convert those zeros to NULL during cleaning. The database rejects zero MPG values.
- Keep vehicle rows only (`PROD_TYPE` / `RCLTYPECD = 'V'`).
- Rows that can't be matched to a car go to `quarantine_rows` with `reason = 'no_matching_vehicle'` and the keys `source_make`, `source_model` and `model_year` in `raw_record`. `v_match_rate` relies on this. A row with an unknown year (`9999`) gets `reason = 'missing_year'`.
- EPA columns to keep: `id, make, model, year, baseModel, displ, cylinders, trany, drive, fuelType1, fuelType2, atvType, VClass, city08, highway08, comb08, combA08, combE, combinedUF, fuelCost08`.

## Queries for the dashboard (Shahad)
```sql
-- Comparison screen: one row per car, in the order you pass them
SELECT * FROM autoatlas.compare_vehicles(ARRAY['HONDA|CR-V|2019','TOYOTA|RAV4|2019'], 'NUS', 12000);
-- Detail: each EPA version of the car, with a note explaining any missing cost
SELECT * FROM autoatlas.fuel_cost_by_variant('NUS', 12000) WHERE vehicle_id = 'HONDA|CR-V|2019';
-- Recall timeline
SELECT * FROM autoatlas.v_recall_history WHERE vehicle_id = 'HONDA|CR-V|2019' ORDER BY report_date DESC;
```
All objects carry the `autoatlas.` prefix, so they work from any connection with no `search_path` setup (this is tested).

**How to label things on the dashboard**
- "Average fuel cost" is an **unweighted** average across the EPA versions that have a price (each version's cost is in cents, and the average is rounded to dollars). It isn't weighted by how many of each version were sold. `n_priced_variants` / `n_variants` shows how many versions were included.
- EVs show efficiency in **MPGe** (`best_combined_mpge`), never in the MPG column. Their fuel cost is blank because electricity prices are out of scope.
- Plug-in hybrids have no full-cost figure. `fuel_cost_by_variant.all_gasoline_scenario_cost` assumes every mile is driven on gasoline. Label it "if driven only on gas", not as expected spending.
- 0 recalls means **no recalls found in the available data**, not that the car has never been recalled.
- Show `gas_price_week` and `complaints_data_as_of` so users can see how recent the data is.
- `associated_campaign_units` (in `v_recall_summary`) adds up each campaign's total affected vehicles across **all** models it covers. It is **not** the number of this model affected, so keep it off the comparison screen.

## Design decisions (changes from the first-draft ERD; `ERD.md` shows the current schema)
1. **`component` lives in `recall_vehicles`.** One recall campaign can list several components.
2. **`complaints.odi_number`:** one owner complaint can span several rows (one per component), with injuries and deaths repeated on each row. **All complaint counts go through `v_complaints_dedup`** (one row per vehicle + complaint), and the Recall Radar features should use it too, so the dashboard and the model count complaints the same way.
3. **New tables:** `gas_prices` (missing from the ERD) and `fuel_product_map` (premium-fuel cars get premium prices).
4. **New `epa_variants` columns:** `fuel_type_2`, `combined_mpg_alt`, `combined_kwh_100mi` and `electric_utility_factor`. These keep plug-in hybrid, EV and flex-fuel cars distinct.
5. **Fuel cost formula:** `annual_miles / combined_mpg × latest regional price for that fuel`. The default is 15,000 miles (EPA's assumption). Negative or missing mileage is rejected. Each version's cost is computed in cents, and the per-car min, average and max are rounded to whole dollars.
6. **Text key** `MAKE|MODEL|YEAR` instead of an integer: any loader can build it on its own, and it's the same every time the pipeline runs.
7. **The risk score is deterministic:** it takes the latest `as_of_date` for the requested model version. If no version is requested and two versions scored the same date, the most recently written one (`created_at`) wins, so version names don't need to sort correctly (`v10` vs `v9`).
8. **Separate reset script:** `01_schema.sql` never deletes anything, and schema changes after the first install should be `ALTER TABLE` scripts.

## Team decisions (resolved)
- [x] **`recall_features` (Recall Radar training table):** stored as Parquet (`data/ml/recall_features.parquet`), not in Postgres. Only the scores go into the database.
- [x] **Recall and complaint source:** recalls first came from the per-car API (245 cars); since PR #9 they come from NHTSA's bulk recall file, covering all 559 cars. Complaints come from the NHTSA complaints download (PR #5).

## Real-data validation (Nov 29, updated Dec 1, 2026)
Results are in [`VALIDATION.md`](VALIDATION.md). Re-run them any time with `psql "$DATABASE_URL" -f sql/validation_checks.sql`.
- [x] EIA product and region codes (confirmed from the EIA workbook)
- [x] EPA fuel types: only Regular/Premium gasoline and conventional hybrids in scope, all mapped
- [x] Missing / unknown / zero values
- [x] Match rate and cross-source coverage (recalls 64.1%, complaints 73.7%; unmatched names are out-of-scope motorcycles, EVs and vans)
- [x] Date range per source
- [x] Re-running the load creates no duplicates
- [x] `EXPLAIN ANALYZE` on `compare_vehicles` (about 40 ms with complaints loaded)
- [x] POTAFF is the same on every row of a campaign (all 748 campaigns)
- [x] Rows sharing an ODI number agree on injuries, deaths, crash, fire and date (8,599 multi-row complaints, 0 disagreements)

## Undercurrents: examples from the database layer
For the team's "Undercurrents of Data Engineering" README section. **Implemented** means it exists and is tested in this folder. **Planned** depends on a teammate's component; move it to Implemented once it actually works.

| Principle | Implemented (database layer) | Planned / depends on integration |
|---|---|---|
| **Scalability** | Indexes on every foreign key and on the date and latest-price lookups. The text `vehicle_id` needs no shared counter, so loaders can build IDs on their own, in parallel. Cleaning and matching run in Polars before loading; loads upsert, so re-runs update rows in place. `compare_vehicles` takes about 40 ms with all 38,857 complaint rows loaded. | Limit the complaint summary to the selected cars if the data grows much larger |
| **Modularity** | Schema, queries and tests live in separate files. The functions give the dashboard a defined interface, so it doesn't need to touch tables directly. | The Streamlit dashboard actually calling those functions |
| **Reusability** | Parameterized functions (region, miles, vehicles). One set of complaint de-duplication rules (`v_complaints_dedup`), which Recall Radar applies the same way, and one name-matching function shared by recalls, complaints and the model. | — |
| **Observability** | `v_match_rate`, `v_source_coverage` and data-date columns in `compare_vehicles`. Every load and the Prefect flow itself are logged in `pipeline_runs`, and the flow checks each load there. | A data-health page in Streamlit |
| **Data governance** | Canonical `vehicle_id`, `vehicle_name_map` with match method and confidence, and `quarantine_rows` with reasons. Constraints enforce the ID format. Name fixes live in a version-controlled alias file (`data/reference/model_aliases.csv`). | — |
| **Reliability** | Primary keys, foreign keys and CHECK constraints. Setup scripts are safe to re-run and run as transactions, and reset is a separate step. 35 automated assertions plus a re-run check, run in GitHub Actions on every pull request and push to `main`. | — |
| **Efficiency** | Indexes on hot paths. Recalls and complaints are aggregated once per campaign or complaint before joining. `EXPLAIN ANALYZE` on the real data is in `VALIDATION.md`. | — |
| **Security** | No credentials in the SQL; the connection comes from `DATABASE_URL` | EIA API key and database password in `.env` / GitHub Secrets, and a read-only role for the dashboard |
