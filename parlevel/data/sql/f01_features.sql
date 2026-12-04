-- name: f01_features
-- purpose: weekly demand features per item; every feature uses only weeks before the target week
-- inputs: as_of DATE (bound by the application)
-- partition_filter: order_date from 2018-01-01 to as_of
-- expected_bytes: 3000000000
-- max_bytes: 8000000000
-- dry_run: skip
-- dry_run_reason: creates a table
CREATE OR REPLACE TABLE `{dataset}.features_weekly`
CLUSTER BY item_number
OPTIONS (labels = [("app", "parlevel")], description = "Weekly demand features. Windows end one week before the target.")
AS
WITH top_items AS (
  SELECT item_number
  FROM `{dataset}.orders`
  WHERE order_date >= DATE_SUB(@as_of, INTERVAL 365 DAY) AND order_date < @as_of
  GROUP BY item_number
  ORDER BY SUM(cases) DESC
  LIMIT 300
),
weekly AS (
  SELECT o.item_number, o.week_start, SUM(o.cases) AS cases, AVG(o.unit_cost) AS unit_cost
  FROM `{dataset}.orders` AS o JOIN top_items USING (item_number)
  WHERE o.order_date >= "2018-01-01" AND o.order_date < @as_of
  GROUP BY o.item_number, o.week_start
),
bounds AS (
  SELECT item_number, MIN(week_start) AS first_week FROM weekly GROUP BY item_number
),
grid AS (
  SELECT b.item_number, w AS week_start, b.first_week
  FROM bounds AS b,
    UNNEST(GENERATE_DATE_ARRAY(b.first_week, DATE_TRUNC(DATE_SUB(@as_of, INTERVAL 8 DAY), WEEK(MONDAY)), INTERVAL 1 WEEK)) AS w
),
series AS (
  SELECT g.item_number, g.week_start, g.first_week, IFNULL(w.cases, 0) AS cases, w.unit_cost
  FROM grid AS g LEFT JOIN weekly AS w USING (item_number, week_start)
)
SELECT
  s.item_number,
  s.week_start,
  s.cases AS target_cases,
  LAG(s.cases, 1) OVER item_weeks AS lag_1,
  LAG(s.cases, 2) OVER item_weeks AS lag_2,
  LAG(s.cases, 4) OVER item_weeks AS lag_4,
  LAG(s.cases, 8) OVER item_weeks AS lag_8,
  LAG(s.cases, 52) OVER item_weeks AS lag_52,
  AVG(s.cases) OVER (item_weeks ROWS BETWEEN 4 PRECEDING AND 1 PRECEDING) AS mean_4,
  AVG(s.cases) OVER (item_weeks ROWS BETWEEN 8 PRECEDING AND 1 PRECEDING) AS mean_8,
  STDDEV(s.cases) OVER (item_weeks ROWS BETWEEN 8 PRECEDING AND 1 PRECEDING) AS std_8,
  (AVG(s.cases) OVER (item_weeks ROWS BETWEEN 4 PRECEDING AND 1 PRECEDING)
   - AVG(s.cases) OVER (item_weeks ROWS BETWEEN 12 PRECEDING AND 9 PRECEDING)) / 8 AS trend,
  LAST_VALUE(s.unit_cost IGNORE NULLS) OVER (item_weeks ROWS BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING) AS unit_cost,
  DATE_DIFF(s.week_start,
    MAX(IF(s.cases > 0, s.week_start, NULL)) OVER (item_weeks ROWS BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING), WEEK) AS weeks_since_order,
  DATE_DIFF(s.week_start, s.first_week, WEEK) < 12 AS new_item,
  i.pack,
  i.category,
  i.vendor_code,
  c.is_holiday_week
FROM series AS s
JOIN `{dataset}.items` AS i USING (item_number)
LEFT JOIN `{dataset}.calendar` AS c USING (week_start)
WINDOW item_weeks AS (PARTITION BY s.item_number ORDER BY s.week_start)
