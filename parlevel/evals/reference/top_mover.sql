-- Reference truth: the top item by cases in a category over the last N weeks, for one planner.
SELECT o.item_number, ROUND(SUM(o.cases), 1) AS recent_cases
FROM `{dataset}.orders` AS o
JOIN `{dataset}.item_planners` AS p USING (item_number)
WHERE o.order_date >= DATE_SUB(DATE(@as_of), INTERVAL 370 DAY)
  AND o.order_date < DATE(@as_of)
  AND p.planner_id = @planner_id
  AND UPPER(o.category) LIKE CONCAT("%", UPPER(@category), "%")
  AND o.week_start > DATE_SUB(DATE_TRUNC(DATE_SUB(DATE(@as_of), INTERVAL 1 DAY), WEEK(MONDAY)), INTERVAL @weeks WEEK)
GROUP BY o.item_number
ORDER BY recent_cases DESC
LIMIT 1
