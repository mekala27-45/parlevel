-- name: c01_vendor_map
-- purpose: give every real vendor a neutral code by dollar rank; kept in the private dataset
-- inputs: none
-- partition_filter: none, reads the public table once
-- expected_bytes: 2500000000
-- max_bytes: 5000000000
-- dry_run: skip
-- dry_run_reason: creates a table
CREATE OR REPLACE TABLE `{private}.vendor_map`
OPTIONS (labels = [("app", "parlevel")], description = "Real vendor to neutral code. Never published.")
AS
WITH totals AS (
  SELECT
    CAST(SAFE_CAST(vendor_number AS FLOAT64) AS INT64) AS vendor_key,
    ARRAY_AGG(vendor_name IGNORE NULLS ORDER BY date DESC LIMIT 1)[SAFE_OFFSET(0)] AS vendor_name,
    SUM(sale_dollars) AS dollars
  FROM `bigquery-public-data.iowa_liquor_sales.sales`
  WHERE vendor_number IS NOT NULL
  GROUP BY vendor_key
)
SELECT
  vendor_key,
  vendor_name,
  FORMAT("Vendor %03d", CAST(ROW_NUMBER() OVER (ORDER BY dollars DESC, vendor_key) AS INT64)) AS vendor_code,
  dollars
FROM totals
WHERE vendor_key IS NOT NULL
