-- name: q_demand_history
-- purpose: weekly cases for one item over the last N weeks before the data window ends
-- inputs: item_number STRING, weeks INT64 (1 to 104)
-- partition_filter: order_date within 104 weeks plus slack of today
-- expected_bytes: 400000000
-- max_bytes: 1000000000
SELECT
  o.week_start,
  ROUND(SUM(o.cases), 1) AS cases,
  COUNT(DISTINCT o.store_number) AS stores
FROM `{dataset}.orders` AS o
CROSS JOIN `{dataset}.data_window` AS w
WHERE o.order_date >= DATE_SUB(CURRENT_DATE(), INTERVAL 800 DAY)
  AND o.item_number = @item_number
  AND o.week_start > DATE_SUB(w.last_week_start, INTERVAL LEAST(GREATEST(@weeks, 1), 104) WEEK)
GROUP BY o.week_start
ORDER BY o.week_start
