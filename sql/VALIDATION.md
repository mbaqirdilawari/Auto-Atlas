# Real-data validation: database layer

Owner: Annemarie · First run Nov 29, 2026; **updated Dec 1, 2026 for PR #9** (full NHTSA recall file, complaints, Recall Radar scores).
Run against a fresh PostgreSQL 16 database loaded from `data/processed/` with `src.load_postgres --init`, `src.load_complaints` and the Recall Radar steps (the same steps as `python -m src.flow --with-ml`).
To re-run: load the database, then `psql "$DATABASE_URL" -f sql/validation_checks.sql`.

## Summary
The full dataset loads cleanly and re-loading changes nothing. Every one of the 559 cars now has its recalls checked, campaign size is filled for all 544 campaigns, and 38,857 complaint rows are linked to 489 cars. The two checks that weren't possible on Nov 29 now pass: campaign size is identical on every row of a campaign, and complaint rows that share an ODI number repeat the same injuries and crash/fire flags, which confirms the de-duplication. Rows rejected during loading are recall and complaint names outside the project's scope (motorcycles, electric cars, vans), kept in `quarantine_rows`.

## Results

| # | Check | Result (Dec 1) | Verdict |
|---|---|---|---|
| 1 | All tests on PR #9 | 35 SQL assertions + re-run check, and 167 Python tests, all pass | Pass |
| 2 | Load | 559 cars, 2,390 EPA variants, 544 recall campaigns, 2,736 recall–car–component links, 20,157 gas prices, 38,857 complaint rows, 559 risk scores | Pass |
| 3 | Rows rejected while loading | Recalls: 1,593 rows under 526 names; complaints: 5,125 rows under 305 names. All in `quarantine_rows` with reason `no_matching_vehicle`, never dropped silently | Pass, see note A |
| 4 | Re-running the load | Row counts in every table identical after loading again; each run logged as `success` in `pipeline_runs` | Pass |
| 5 | EPA fuel types | 4 combinations: Regular or Premium Gasoline, with or without a conventional hybrid. All map to an EIA price | Pass |
| 6 | Missing / zero values | 0 missing MPG, engine size or drive; MPG 11 to 57 | Pass |
| 7 | Fuel costs | All 2,390 variants priced; Toyota Prius from $767/yr to Mercedes G-Class up to $5,121/yr (U.S. average, 12,000 mi) | Pass |
| 8 | EIA codes and dates | Regular (`EPMR`) and Premium (`EPMP`) in all 28 regions, weekly from Jan 6, 2020 to Nov 23, 2026 | Pass |
| 9 | Name matching: recalls | 941 NHTSA names matched (exact 320, after cleaning 596, alias 25); 526 unmatched; match rate 64.1% | Pass, see note A |
| 10 | Name matching: complaints | 853 matched (exact 344, after cleaning 487, alias 22); 305 unmatched; match rate 73.7% | Pass, see note A |
| 11 | Recall coverage | All 559 cars checked (`recalls_checked` true); 473 have at least one recall, 86 have none; maximum 36 (2020 Mercedes-Benz GLE-Class). No NHTSA-only cars | Pass |
| 12 | Campaign size (POTAFF) | Filled for all 544 campaigns, and identical on every row of all 748 campaigns in `recalls_flat.csv`, so storing it once per campaign is correct. Who started the recall: manufacturer 525, NHTSA (ODI) 17, OVSC 2 | Pass, see note C |
| 13 | Complaints de-duplication | 27,145 complaints (vehicle + ODI number); 8,599 of them span 2 or 3 rows, and in every one the rows agree on injuries, deaths, crash, fire and date. Example: the 2021 Honda CR-V has 18 injuries counted once per complaint; summing raw rows would give 27 | Pass |
| 14 | Complaint coverage | 489 of 559 cars have complaints; 70 have none in the data. 19 ODI numbers are filed against two cars and count once for each | Pass, see note D |
| 15 | Date coverage | Recalls Mar 27, 2019 to Nov 12, 2026; complaints Jun 30, 2019 to Nov 24, 2026; EPA model years 2020–2025; gas prices Jan 2020 to Nov 2026 | Pass |
| 16 | Broad groupings | EPA's `baseModel` still groups some families (`PORSCHE\|911` has 33 trims in 2022; BMW M2, M3 and M5 share `M`). The cost range covers the whole family | Known limit |
| 17 | Performance | `compare_vehicles` for 4 cars about 40 ms (was 6 ms with no complaints); `fuel_cost_by_vehicle` for all 559 cars about 5–10 ms; the complaint summary is most of the 40 ms. Fast enough for the dashboard; no index changes needed | Pass, see note E |

**The comparison on the real data** (`compare_vehicles`, U.S. average, 12,000 mi; regular $3.642, premium $4.694, week of Nov 23, 2026). Fuel costs are unchanged; recall counts now come from the full file:

| Car | Yearly fuel cost | Recalls (Nov 29 → Dec 1) | Complaints, last 12 months | Recalls checked |
|---|---|---|---|---|
| Toyota RAV4 2021 | $1,093–$1,561 | 1 → 1 (23V865000; 4 other recalls are RAV4 Prime only) | 67 | Yes |
| Honda CR-V 2021 | $1,150–$1,507 | unknown → 5 | 127 | Yes (was No) |
| BMW X5 2021 | $2,449–$3,755 | 0 → 12 | 41 | Yes |
| Porsche 911 2022 | $2,682–$3,521 | 4 → 8 | 3 | Yes |

The BMW X5 shows why the full file matters: the earlier per-car API lookup was marked as checked but returned none of its 12 recalls.

## Notes for the team
- **A. Rejected names are out of scope, not errors.** The largest groups are motorcycles (BMW K 1600, R 1250, S 1000; Honda Rebel, Gold Wing), electric cars (Porsche Taycan, Audi e-tron) and vans (Mercedes-Benz Sprinter), none of which are in the EPA gasoline data. The match rate is now meaningful because unmatched names go to quarantine instead of becoming a car of their own. `quarantine_rows` keeps every run's rejections (each with its `run_id`), so it grows with each load; the match-rate view counts distinct names and isn't affected.
- **B. "0 recalls" now means none found in NHTSA's full recall file** for every car, not "unknown".
- **C. `associated_campaign_units` is now filled but is still a campaign-wide total** across every model the campaign covers. If the dashboard shows it, label it "vehicles in the campaign (all models)", not "vehicles of this model affected".
- **D. 70 cars have no complaint rows.** Show "no complaints in the data" for them rather than implying a clean record.
- **E. If the comparison ever feels slow**, the complaint summary could be limited to the selected cars. Not needed at this size.

## Checklist status (from `sql/README.md`)
- [x] EIA product and region codes
- [x] EPA fuel types: 4 combinations, all mapped
- [x] Missing / unknown / zero values
- [x] Match rate and coverage
- [x] Date range per source
- [x] Re-runs don't duplicate
- [x] `EXPLAIN ANALYZE` on `compare_vehicles`
- [x] POTAFF consistency within each campaign (all 748 consistent)
- [x] CMPLID unique (primary key) and ODINO repetition (8,599 complaints span several rows, all consistent)
