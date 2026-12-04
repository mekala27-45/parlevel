-- name: c08_quality_counts
-- purpose: data quality counts for the evidence file; nothing is dropped without a count
-- inputs: none
-- partition_filter: all partitions of orders, plus the public table once
-- expected_bytes: 2500000000
-- max_bytes: 6000000000
-- dry_run: skip
-- dry_run_reason: run once after curation
WITH src AS (
  SELECT
    COUNT(*) AS source_rows,
    COUNTIF(invoice_and_item_number IS NULL OR date IS NULL OR store_number IS NULL OR item_number IS NULL) AS missing_keys,
    COUNTIF(bottles_sold <= 0 OR bottles_sold IS NULL) AS non_positive_bottles,
    COUNTIF(pack <= 0 OR pack IS NULL) AS zero_pack,
    COUNT(*) - COUNT(DISTINCT invoice_and_item_number) AS duplicate_lines,
    MIN(date) AS first_date,
    MAX(date) AS last_date
  FROM `bigquery-public-data.iowa_liquor_sales.sales`
),
cur AS (
  SELECT COUNT(*) AS curated_rows, COUNT(DISTINCT store_number) AS stores,
    COUNT(DISTINCT item_number) AS items, COUNT(DISTINCT vendor_code) AS vendors,
    COUNT(DISTINCT order_date) AS order_days
  FROM `{dataset}.orders`
  WHERE order_date >= "2012-01-01"
),
days AS (
  SELECT COUNT(*) AS weekdays_in_range
  FROM src, UNNEST(GENERATE_DATE_ARRAY(src.first_date, src.last_date)) AS d
  WHERE EXTRACT(DAYOFWEEK FROM d) BETWEEN 2 AND 6
),
weekday_gaps AS (
  SELECT COUNT(*) AS weekdays_without_orders
  FROM src, UNNEST(GENERATE_DATE_ARRAY(src.first_date, src.last_date)) AS d
  WHERE EXTRACT(DAYOFWEEK FROM d) BETWEEN 2 AND 6
    AND d NOT IN (SELECT DISTINCT order_date FROM `{dataset}.orders` WHERE order_date >= "2012-01-01")
),
q AS (SELECT reason, COUNT(*) AS n FROM `{dataset}.quarantine` GROUP BY reason),
renamed AS (SELECT COUNTIF(name_versions > 1) AS items_that_changed_name FROM `{dataset}.items`)
SELECT
  src.*, cur.*, days.weekdays_in_range, weekday_gaps.weekdays_without_orders,
  renamed.items_that_changed_name,
  (SELECT ARRAY_AGG(STRUCT(reason, n) ORDER BY n DESC) FROM q) AS quarantine_by_reason
FROM src, cur, days, weekday_gaps, renamed
