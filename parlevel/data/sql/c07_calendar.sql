-- name: c07_calendar
-- purpose: one row per week with US holiday flags that move receiving and demand
-- inputs: none
-- partition_filter: none, generated
-- expected_bytes: 0
-- max_bytes: 10485760
-- dry_run: skip
-- dry_run_reason: creates a table
CREATE OR REPLACE TABLE `{dataset}.calendar`
OPTIONS (labels = [("app", "parlevel")])
AS
WITH weeks AS (
  SELECT week_start
  FROM UNNEST(GENERATE_DATE_ARRAY("2011-12-26", DATE_ADD(CURRENT_DATE(), INTERVAL 1 YEAR), INTERVAL 1 WEEK)) AS week_start
),
holidays AS (
  SELECT y, DATE(y, 1, 1) AS d, "new year" AS holiday FROM UNNEST(GENERATE_ARRAY(2012, 2028)) AS y
  UNION ALL SELECT y, DATE(y, 7, 4), "independence day" FROM UNNEST(GENERATE_ARRAY(2012, 2028)) AS y
  UNION ALL SELECT y, DATE(y, 12, 25), "christmas" FROM UNNEST(GENERATE_ARRAY(2012, 2028)) AS y
  UNION ALL
  SELECT y, DATE_ADD(DATE(y, 11, 1), INTERVAL MOD(4 - EXTRACT(DAYOFWEEK FROM DATE(y, 11, 1)) + 7, 7) + 21 DAY), "thanksgiving"
  FROM UNNEST(GENERATE_ARRAY(2012, 2028)) AS y
  UNION ALL
  SELECT y, DATE_SUB(DATE(y, 5, 31), INTERVAL MOD(EXTRACT(DAYOFWEEK FROM DATE(y, 5, 31)) - 2 + 7, 7) DAY), "memorial day"
  FROM UNNEST(GENERATE_ARRAY(2012, 2028)) AS y
  UNION ALL
  SELECT y, DATE_ADD(DATE(y, 9, 1), INTERVAL MOD(2 - EXTRACT(DAYOFWEEK FROM DATE(y, 9, 1)) + 7, 7) DAY), "labor day"
  FROM UNNEST(GENERATE_ARRAY(2012, 2028)) AS y
)
SELECT
  w.week_start,
  EXTRACT(YEAR FROM w.week_start) AS year,
  EXTRACT(ISOWEEK FROM w.week_start) AS iso_week,
  LOGICAL_OR(h.holiday IS NOT NULL) AS is_holiday_week,
  STRING_AGG(h.holiday, ", ") AS holidays
FROM weeks AS w
LEFT JOIN holidays AS h ON h.d BETWEEN w.week_start AND DATE_ADD(w.week_start, INTERVAL 6 DAY)
GROUP BY w.week_start
