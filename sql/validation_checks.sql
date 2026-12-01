-- =====================================================================
-- AutoAtlas — real-data validation checks (read-only)
-- Run after `make load` to re-check the loaded data:
--   psql "$DATABASE_URL" -f sql/validation_checks.sql
-- Results (first run Nov 29, 2026; updated Dec 1 for the full recall file and
-- complaints) are written up in sql/VALIDATION.md.
-- =====================================================================

\echo '== 1. EPA fuel type / powertrain combinations, and whether each has an EIA price'
SELECT e.fuel_type, e.fuel_type_2, e.powertrain, count(*) AS variants,
       bool_or(m.epa_fuel_type IS NULL) AS unmapped
FROM   autoatlas.epa_variants e
LEFT   JOIN autoatlas.fuel_product_map m ON m.epa_fuel_type = e.fuel_type
GROUP  BY 1, 2, 3 ORDER BY 4 DESC;

\echo '== 2. Missing or out-of-range values in epa_variants'
SELECT count(*) FILTER (WHERE combined_mpg IS NULL)   AS null_mpg,
       min(combined_mpg)                              AS min_mpg,
       max(combined_mpg)                              AS max_mpg,
       count(*) FILTER (WHERE engine_displ_l IS NULL) AS null_displ,
       count(*) FILTER (WHERE drive IS NULL)          AS null_drive
FROM   autoatlas.epa_variants;

\echo '== 3. Why any variant has no fuel cost (U.S. average, 15,000 mi)'
SELECT coalesce(cost_note, '(priced)') AS note, count(*)
FROM   autoatlas.fuel_cost_by_variant() GROUP BY 1 ORDER BY 2 DESC;

\echo '== 4. Matching and coverage'
SELECT * FROM autoatlas.v_match_method_distribution ORDER BY 1, 2;
SELECT * FROM autoatlas.v_match_rate ORDER BY 1;
SELECT * FROM autoatlas.v_source_coverage;
SELECT count(*) FILTER (WHERE in_epa)     AS epa_cars,
       count(*) FILTER (WHERE NOT in_epa) AS nhtsa_only_cars,
       count(*) FILTER (WHERE in_nhtsa)   AS recall_lookup_run
FROM   autoatlas.vehicles;

\echo '== 5. Recalls: date range, campaign size filled, and who started them'
SELECT count(*) AS campaigns, count(vehicles_affected) AS with_potaff,
       count(influenced_by) AS with_influenced_by,
       min(report_date), max(report_date)
FROM   autoatlas.recalls;
SELECT influenced_by, count(*) FROM autoatlas.recalls GROUP BY 1 ORDER BY 2 DESC;
SELECT count(*) FILTER (WHERE recall_count > 0) AS cars_with_recalls,
       count(*) FILTER (WHERE recall_count = 0) AS cars_without,
       max(recall_count)                       AS max_recalls
FROM   autoatlas.v_recall_summary;

\echo '== 5b. Complaints: rows sharing an ODI number must agree (both "disagrees" columns should be 0)'
WITH g AS (
    SELECT vehicle_id, odi_number, count(*) AS n,
           count(DISTINCT injuries) AS di, count(DISTINCT deaths) AS dd,
           count(DISTINCT crash)    AS dc, count(DISTINCT fire)   AS df,
           count(DISTINCT received_date) AS dr
    FROM   autoatlas.complaints GROUP BY 1, 2)
SELECT count(*)                                              AS complaints,
       count(*) FILTER (WHERE n > 1)                         AS multi_row,
       max(n)                                                AS max_rows,
       count(*) FILTER (WHERE di > 1 OR dd > 1 OR dc > 1 OR df > 1) AS severity_disagrees,
       count(*) FILTER (WHERE dr > 1)                        AS date_disagrees
FROM   g;
SELECT count(DISTINCT vehicle_id) AS cars_with_complaints,
       min(received_date), max(received_date)
FROM   autoatlas.complaints;

\echo '== 5c. Rejected names by source (out-of-scope models: motorcycles, EVs, vans)'
SELECT source, reason, count(DISTINCT raw_record ->> 'source_model') AS names
FROM   autoatlas.quarantine_rows GROUP BY 1, 2 ORDER BY 1, 2;

\echo '== 6. Gas prices: coverage by fuel grade'
SELECT product_code, count(DISTINCT region_code) AS regions,
       min(week_date), max(week_date),
       min(price_usd_per_gal), max(price_usd_per_gal)
FROM   autoatlas.gas_prices GROUP BY 1;

\echo '== 7. Fuel-cost sanity: cheapest and most expensive cars (U.S., 12,000 mi)'
(SELECT vehicle_id, n_variants, best_combined_mpg, min_annual_fuel_cost, max_annual_fuel_cost
 FROM autoatlas.fuel_cost_by_vehicle('NUS', 12000)
 WHERE min_annual_fuel_cost IS NOT NULL ORDER BY min_annual_fuel_cost LIMIT 3)
UNION ALL
(SELECT vehicle_id, n_variants, best_combined_mpg, min_annual_fuel_cost, max_annual_fuel_cost
 FROM autoatlas.fuel_cost_by_vehicle('NUS', 12000)
 WHERE max_annual_fuel_cost IS NOT NULL ORDER BY max_annual_fuel_cost DESC LIMIT 3);

\echo '== 8. Broadest groupings (most EPA trims under one car)'
SELECT vehicle_id, count(*) AS trims, min(combined_mpg), max(combined_mpg)
FROM   autoatlas.epa_variants GROUP BY 1 ORDER BY 2 DESC LIMIT 5;

\echo '== 9. Load history'
SELECT run_id, flow_name, status, rows_loaded, rows_rejected, started_at
FROM   autoatlas.pipeline_runs ORDER BY run_id;

\echo '== 10. Query performance of the dashboard comparison'
EXPLAIN (ANALYZE, SUMMARY ON)
SELECT * FROM autoatlas.compare_vehicles(
    ARRAY['TOYOTA|RAV4|2021','HONDA|CR-V|2021','BMW|X5|2021','PORSCHE|911|2022'], 'NUS', 12000);
