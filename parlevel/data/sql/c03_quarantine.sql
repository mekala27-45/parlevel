-- name: c03_quarantine
-- purpose: every source row left out of orders, with the reason
-- inputs: none
-- partition_filter: none, reads the public table once
-- expected_bytes: 3000000000
-- max_bytes: 8000000000
-- dry_run: skip
-- dry_run_reason: creates a table
CREATE OR REPLACE TABLE `{dataset}.quarantine`
OPTIONS (labels = [("app", "parlevel")], description = "Rows left out of orders, with the reason.")
AS
WITH src AS (
  SELECT
    invoice_and_item_number AS invoice_line_id,
    date AS order_date,
    store_number,
    item_number,
    vendor_number,
    pack,
    bottles_sold AS bottles,
    ROW_NUMBER() OVER (PARTITION BY invoice_and_item_number ORDER BY date) AS copy_number
  FROM `bigquery-public-data.iowa_liquor_sales.sales`
)
SELECT
  invoice_line_id,
  order_date,
  store_number,
  item_number,
  CASE
    WHEN invoice_line_id IS NULL THEN "missing invoice line id"
    WHEN copy_number > 1 THEN "duplicate invoice line"
    WHEN order_date IS NULL THEN "missing date"
    WHEN store_number IS NULL THEN "missing store"
    WHEN item_number IS NULL THEN "missing item"
    WHEN SAFE_CAST(vendor_number AS FLOAT64) IS NULL THEN "missing or unreadable vendor"
    WHEN pack IS NULL OR pack <= 0 THEN "pack is zero or missing"
    WHEN bottles IS NULL OR bottles <= 0 THEN "bottles sold is zero or negative"
  END AS reason
FROM src
WHERE invoice_line_id IS NULL
  OR copy_number > 1
  OR order_date IS NULL
  OR store_number IS NULL
  OR item_number IS NULL
  OR SAFE_CAST(vendor_number AS FLOAT64) IS NULL
  OR pack IS NULL OR pack <= 0
  OR bottles IS NULL OR bottles <= 0
