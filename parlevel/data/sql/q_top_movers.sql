-- name: q_top_movers
-- purpose: items in a category with the most cases in the last N weeks, against the N weeks before
-- inputs: category STRING, weeks INT64 (1 to 26)
-- partition_filter: order_date within 400 days of today
-- expected_bytes: 400000000
-- max_bytes: 1000000000
WITH w AS (SELECT last_week_start, LEAST(GREATEST(@weeks, 1), 26) AS n FROM `{dataset}.data_window`),
per_item AS (
  SELECT
    o.item_number,
    SUM(IF(o.week_start > DATE_SUB(w.last_week_start, INTERVAL w.n WEEK), o.cases, 0)) AS recent_cases,
    SUM(IF(o.week_start <= DATE_SUB(w.last_week_start, INTERVAL w.n WEEK), o.cases, 0)) AS prior_cases
  FROM `{dataset}.orders` AS o, w
  WHERE o.order_date >= DATE_SUB(CURRENT_DATE(), INTERVAL 400 DAY)
    AND UPPER(o.category) LIKE CONCAT("%", UPPER(@category), "%")
    AND o.week_start > DATE_SUB(w.last_week_start, INTERVAL 2 * w.n WEEK)
  GROUP BY o.item_number
)
SELECT
  p.item_number,
  i.item_name,
  i.vendor_code,
  ROUND(p.recent_cases, 1) AS recent_cases,
  ROUND(p.prior_cases, 1) AS prior_cases,
  ROUND(SAFE_DIVIDE(p.recent_cases - p.prior_cases, p.prior_cases) * 100, 1) AS change_pct
FROM per_item AS p
JOIN `{dataset}.items` AS i USING (item_number)
ORDER BY p.recent_cases DESC
LIMIT 25
