-- name: c06_vendors
-- purpose: published vendor table, neutral codes only, no real names
-- inputs: none
-- partition_filter: all partitions, run once after curation
-- expected_bytes: 600000000
-- max_bytes: 2000000000
-- dry_run: skip
-- dry_run_reason: creates a table
CREATE OR REPLACE TABLE `{dataset}.vendors`
OPTIONS (labels = [("app", "parlevel")])
AS
SELECT
  vendor_code,
  COUNT(DISTINCT item_number) AS items,
  ROUND(SUM(cases), 1) AS total_cases,
  MIN(order_date) AS first_order,
  MAX(order_date) AS last_order
FROM `{dataset}.orders`
WHERE order_date >= "2012-01-01"
GROUP BY vendor_code
