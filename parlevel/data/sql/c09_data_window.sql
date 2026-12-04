-- name: c09_data_window
-- purpose: the last order date in the data; the planner's today is the day after it
-- inputs: none
-- partition_filter: last 2 years of orders
-- expected_bytes: 200000000
-- max_bytes: 1000000000
-- dry_run: skip
-- dry_run_reason: creates a table
CREATE OR REPLACE TABLE `{dataset}.data_window`
OPTIONS (labels = [("app", "parlevel")])
AS
SELECT
  MAX(order_date) AS last_order_date,
  DATE_ADD(MAX(order_date), INTERVAL 1 DAY) AS as_of_date,
  DATE_TRUNC(MAX(order_date), WEEK(MONDAY)) AS last_week_start
FROM `{dataset}.orders`
WHERE order_date >= DATE_SUB(CURRENT_DATE(), INTERVAL 730 DAY)
