-- Reference truth: cases for one item in the last complete week before as_of, as demand_history returns it.
SELECT o.week_start, ROUND(SUM(o.cases), 1) AS cases
FROM `{dataset}.orders` AS o
WHERE o.order_date >= DATE_SUB(DATE(@as_of), INTERVAL 40 DAY)
  AND o.order_date < DATE(@as_of)
  AND o.item_number = @item_number
  AND o.week_start = DATE_SUB(DATE_TRUNC(DATE_SUB(DATE(@as_of), INTERVAL 1 DAY), WEEK(MONDAY)), INTERVAL 1 WEEK)
GROUP BY o.week_start
