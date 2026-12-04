-- name: c02_orders
-- purpose: curated invoice lines, one row per unique line, vendors as neutral codes
-- inputs: none
-- partition_filter: none, reads the public table once
-- expected_bytes: 6000000000
-- max_bytes: 12000000000
-- dry_run: skip
-- dry_run_reason: creates a table
CREATE OR REPLACE TABLE `{dataset}.orders`
PARTITION BY DATE_TRUNC(order_date, MONTH)
CLUSTER BY item_number, store_number
OPTIONS (
  require_partition_filter = TRUE,
  labels = [("app", "parlevel")],
  description = "Iowa liquor invoice lines (public data). Vendors carry neutral codes."
)
AS
WITH src AS (
  SELECT
    invoice_and_item_number AS invoice_line_id,
    date AS order_date,
    store_number,
    INITCAP(city) AS city,
    INITCAP(county) AS county,
    category_name AS category,
    CAST(SAFE_CAST(vendor_number AS FLOAT64) AS INT64) AS vendor_key,
    item_number,
    item_description AS item_name,
    pack,
    bottle_volume_ml AS bottle_ml,
    state_bottle_cost AS unit_cost,
    bottles_sold AS bottles,
    sale_dollars AS dollars,
    ROW_NUMBER() OVER (PARTITION BY invoice_and_item_number ORDER BY date) AS copy_number
  FROM `bigquery-public-data.iowa_liquor_sales.sales`
)
SELECT
  s.invoice_line_id,
  s.order_date,
  DATE_TRUNC(s.order_date, WEEK(MONDAY)) AS week_start,
  s.store_number,
  s.city,
  s.county,
  s.category,
  v.vendor_code,
  s.item_number,
  s.item_name,
  s.pack,
  s.bottle_ml,
  s.unit_cost,
  s.bottles,
  ROUND(s.bottles / s.pack, 4) AS cases,
  s.dollars
FROM src AS s
JOIN `{private}.vendor_map` AS v USING (vendor_key)
WHERE s.copy_number = 1
  AND s.invoice_line_id IS NOT NULL
  AND s.order_date IS NOT NULL
  AND s.store_number IS NOT NULL
  AND s.item_number IS NOT NULL
  AND s.pack > 0
  AND s.bottles > 0
