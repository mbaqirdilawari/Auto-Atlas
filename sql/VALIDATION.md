# Real-data validation: database layer

Owner: Annemarie · Run on Nov 29, 2026 against the cleaned CSVs in `data/processed/`, loaded with `src/load_postgres.py` (PR #3) into PostgreSQL 16.
To re-run: `make load`, then `psql "$DATABASE_URL" -f sql/validation_checks.sql`.

## Summary
The real data loads cleanly with **0 rejected rows**. Every EPA configuration gets a fuel cost, re-loading changes nothing, and the dashboard query takes about 6 ms. The main limits come from scope and from the data sources, not from the database: recall coverage is partial, there are no complaints yet, and the recall data has no campaign size.

## Results

| # | Check | Result | Verdict |
|---|---|---|---|
| 1 | All tests on PR #3 | 35 SQL assertions + 17 Python tests pass, including the end-to-end CSV → PostgreSQL → `compare_vehicles` test | Pass |
| 2 | Load | 560 cars, 2,390 EPA variants, 214 recall campaigns, 528 recall–car–component links, 20,157 gas prices, 0 rejected | Pass |
| 3 | Re-running the load | Row counts identical before and after; both runs logged as `success` in `pipeline_runs` | Pass |
| 4 | EPA fuel types | Only 4 combinations: Regular or Premium Gasoline, with or without a conventional hybrid. All map to an EIA price. No EV, plug-in hybrid or flex-fuel variants are in scope (gasoline-only filter), so those code paths are covered only by the sample-data tests. | Pass |
| 5 | Missing / zero values | 0 missing MPG, engine size or drive. MPG ranges from 11 to 57. The secondary fuel fields (`combA08`, `combE`, `combinedUF`) aren't loaded, which is expected for gasoline-only vehicles. | Pass |
| 6 | Fuel costs | All 2,390 variants priced. Extremes are plausible: Toyota Prius at $767/yr, Mercedes G-Class at up to $5,121/yr (U.S. average, 12,000 mi). | Pass |
| 7 | EIA codes and dates | Regular (`EPMR`) and Premium (`EPMP`) in all 28 regions, weekly from Jan 6, 2020 to Nov 23, 2026. Codes confirmed from the EIA workbook (see PR #3). | Pass |
| 8 | Name matching | NHTSA recall names: 412 matched (137 exact, 275 after cleaning). 245 of 246 looked-up cars also have EPA data (99.6%). The one NHTSA-only car is `AUDI\|A3\|2021`. | Pass, see note A |
| 9 | Recall coverage | 245 of 559 EPA cars have had a recall lookup (`recalls_checked`). 144 cars have at least one recall, with a maximum of 16. | Partial, see note B |
| 10 | Recall campaign fields | `vehicles_affected` (POTAFF) and `influenced_by` are empty for all 214 campaigns, because `recalls_clean.csv` has no such columns. (The ingestion keeps selected fields from the NHTSA API response; whether the API offers campaign size wasn't checked.) The POTAFF consistency check is therefore not applicable. | Limited, see note C |
| 11 | Complaints | The table is empty (not part of the ingestion scope yet). The CMPLID / ODINO checks are not applicable until complaints are loaded. | Not yet, see note D |
| 12 | Date coverage | Recalls are dated Jun 12, 2019 to Oct 16, 2026. EPA covers model years 2020–2025. Gas prices run Jan 2020 to Nov 2026. The sources line up. | Pass |
| 13 | Broad groupings | EPA's `baseModel` groups some families: `PORSCHE\|911` has up to 38 trims (15–21 MPG), and `BMW\|M` has 37 (16–25 MPG). The cost range covers the whole family. | Known limit |
| 14 | Performance | `compare_vehicles` for 4 cars runs in about 6 ms (`EXPLAIN ANALYZE`), and `fuel_cost_by_vehicle` across all 559 cars in about 5 ms. No extra indexes needed at this size. | Pass |

The comparison query returns the same values reported in the database/CI handoff. For example, RAV4 2021: 7 trims, $1,093–$1,561 a year, 1 recall, checked.

## Notes for the team
- **A. `v_match_rate` shows 100%, but that's because of how the loader works.** NHTSA names that fit no EPA car become their own car (`in_epa = false`) instead of going to `quarantine_rows`, so no names count as unmatched. For the report, use `v_source_coverage` (99.6%) and the recall lookup coverage (245 of 559 EPA cars) as the real coverage numbers.
- **B. Recall counts of 0 are only meaningful when `recalls_checked` is true.** The dashboard should show "unknown" otherwise (already in the handoff). Extending the NHTSA lookups to the other 314 cars is the biggest data improvement left.
- **C. Keep `associated_campaign_units` and `nhtsa_influenced_count` off the dashboard.** They are always empty or 0 with the current recall data. Filling them would mean either keeping more fields from the NHTSA API (if it provides them) or using the NHTSA bulk recall file (`FLAT_RCL`), which has POTAFF and INFLUENCED_BY. This is optional.
- **D. Complaints are empty, so the complaint columns in `compare_vehicles` return 0 or empty.** Recall Radar (the planned ML model) depends on complaint data. Either complaints get added to ingestion, or the ML part needs a different input. This is a team decision.

## Checklist status (from `sql/README.md`)
- [x] EIA product and region codes
- [x] EPA fuel types: only 4 combinations, all mapped
- [x] Missing / unknown / zero values
- [x] Match rate and coverage (see note A)
- [x] Date range per source
- [x] Re-runs don't duplicate (upserts, verified)
- [x] `EXPLAIN ANALYZE` on `compare_vehicles`
- [ ] ~~POTAFF consistency~~ Not applicable: no POTAFF column in the recall data (note C)
- [ ] ~~CMPLID / ODINO checks~~ Not applicable until complaints are loaded (note D)
