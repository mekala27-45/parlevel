-- name: q_demand_history
-- purpose: weekly cases for one item over the last N weeks before the data window ends
-- inputs: item_number STRING, weeks INT64 (1 to 104), as_of DATE (bound by the application)
-- partition_filter: order_date within 735 days before as_of
-- expected_bytes: 400000000
-- max_bytes: 1000000000
SELECT
  o.week_start,
  ROUND(SUM(o.cases), 1) AS cases,
  COUNT(DISTINCT o.store_number) AS stores
FROM `{dataset}.orders` AS o
WHERE o.order_date >= DATE_SUB(@as_of, INTERVAL 735 DAY)
  AND o.order_date < @as_of
  AND o.item_number = @item_number
  AND o.week_start > DATE_SUB(DATE_TRUNC(DATE_SUB(@as_of, INTERVAL 1 DAY), WEEK(MONDAY)), INTERVAL LEAST(GREATEST(@weeks, 1), 104) WEEK)
GROUP BY o.week_start
ORDER BY o.week_start
