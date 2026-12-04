-- name: c05_stores
-- purpose: one row per store, named by number and city only
-- inputs: none
-- partition_filter: all partitions, run once after curation
-- expected_bytes: 800000000
-- max_bytes: 2000000000
-- dry_run: skip
-- dry_run_reason: creates a table
CREATE OR REPLACE TABLE `{dataset}.stores`
OPTIONS (labels = [("app", "parlevel")])
AS
SELECT
  store_number,
  ARRAY_AGG(city IGNORE NULLS ORDER BY order_date DESC LIMIT 1)[SAFE_OFFSET(0)] AS city,
  ARRAY_AGG(county IGNORE NULLS ORDER BY order_date DESC LIMIT 1)[SAFE_OFFSET(0)] AS county,
  MIN(order_date) AS first_order,
  MAX(order_date) AS last_order
FROM `{dataset}.orders`
WHERE order_date >= "2012-01-01"
GROUP BY store_number
