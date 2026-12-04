-- name: q_seed_items
-- purpose: items that make up most of the volume, with average weekly cases over the last 8 weeks
-- inputs: as_of DATE (keeps the top 2000 items by 52 week cases)
-- partition_filter: order_date within 370 days before as_of
-- expected_bytes: 500000000
-- max_bytes: 1500000000
WITH w AS (SELECT DATE_TRUNC(DATE_SUB(@as_of, INTERVAL 1 DAY), WEEK(MONDAY)) AS last_week_start),
weekly AS (
  SELECT o.item_number, o.week_start, SUM(o.cases) AS cases
  FROM `{dataset}.orders` AS o, w
  WHERE o.order_date >= DATE_SUB(@as_of, INTERVAL 370 DAY)
    AND o.order_date < @as_of
    AND o.week_start > DATE_SUB(w.last_week_start, INTERVAL 52 WEEK)
  GROUP BY o.item_number, o.week_start
),
per_item AS (
  SELECT
    item_number,
    SUM(cases) AS cases_52w,
    SUM(IF(week_start > DATE_SUB((SELECT last_week_start FROM w), INTERVAL 8 WEEK), cases, 0)) / 8 AS avg_weekly_8w
  FROM weekly
  GROUP BY item_number
)
SELECT
  p.item_number,
  i.item_name,
  i.category,
  i.vendor_code,
  i.pack,
  i.unit_cost,
  ROUND(p.cases_52w, 1) AS cases_52w,
  ROUND(p.avg_weekly_8w, 2) AS avg_weekly_cases
FROM per_item AS p
JOIN `{dataset}.items` AS i USING (item_number)
WHERE p.avg_weekly_8w > 0
ORDER BY p.cases_52w DESC
LIMIT 2000
