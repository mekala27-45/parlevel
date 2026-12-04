-- name: v02_item_rolling_7d
-- purpose: view, cases per item per day with a trailing seven day average
-- inputs: none
-- partition_filter: order_date within 400 days of today
-- expected_bytes: 0
-- max_bytes: 10485760
-- dry_run: skip
-- dry_run_reason: creates a view
CREATE OR REPLACE VIEW `{dataset}.item_rolling_7d`
OPTIONS (labels = [("app", "parlevel")])
AS
WITH daily AS (
  SELECT item_number, order_date, SUM(cases) AS cases
  FROM `{dataset}.orders`
  WHERE order_date >= DATE_SUB(CURRENT_DATE(), INTERVAL 400 DAY)
  GROUP BY item_number, order_date
)
SELECT
  item_number,
  order_date,
  cases,
  AVG(cases) OVER (
    PARTITION BY item_number
    ORDER BY UNIX_DATE(order_date)
    RANGE BETWEEN 6 PRECEDING AND CURRENT ROW
  ) AS cases_avg_7d
FROM daily
