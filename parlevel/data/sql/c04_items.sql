-- name: c04_items
-- purpose: one row per item with its latest name, vendor code, pack and cost
-- inputs: none
-- partition_filter: all partitions, run once after curation
-- expected_bytes: 2500000000
-- max_bytes: 5000000000
-- dry_run: skip
-- dry_run_reason: creates a table
CREATE OR REPLACE TABLE `{dataset}.items`
CLUSTER BY item_number
OPTIONS (labels = [("app", "parlevel")])
AS
SELECT
  item_number,
  ARRAY_AGG(item_name IGNORE NULLS ORDER BY order_date DESC LIMIT 1)[SAFE_OFFSET(0)] AS item_name,
  COUNT(DISTINCT item_name) AS name_versions,
  APPROX_TOP_COUNT(category, 1)[SAFE_OFFSET(0)].value AS category,
  APPROX_TOP_COUNT(vendor_code, 1)[SAFE_OFFSET(0)].value AS vendor_code,
  APPROX_TOP_COUNT(pack, 1)[SAFE_OFFSET(0)].value AS pack,
  APPROX_TOP_COUNT(bottle_ml, 1)[SAFE_OFFSET(0)].value AS bottle_ml,
  ARRAY_AGG(unit_cost IGNORE NULLS ORDER BY order_date DESC LIMIT 1)[SAFE_OFFSET(0)] AS unit_cost,
  MIN(order_date) AS first_order,
  MAX(order_date) AS last_order,
  ROUND(SUM(cases), 1) AS total_cases
FROM `{dataset}.orders`
WHERE order_date >= "2012-01-01"
GROUP BY item_number
