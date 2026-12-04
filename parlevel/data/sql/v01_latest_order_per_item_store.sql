-- name: v01_latest_order_per_item_store
-- purpose: view, the latest order line per item per store in the last 400 days
-- inputs: none
-- partition_filter: order_date within 730 days of today
-- expected_bytes: 0
-- max_bytes: 10485760
-- dry_run: skip
-- dry_run_reason: creates a view
CREATE OR REPLACE VIEW `{dataset}.latest_order_per_item_store`
OPTIONS (labels = [("app", "parlevel")])
AS
SELECT
  item_number,
  store_number,
  latest.order_date,
  latest.cases,
  latest.invoice_line_id
FROM (
  SELECT
    item_number,
    store_number,
    ARRAY_AGG(STRUCT(order_date, cases, invoice_line_id) ORDER BY order_date DESC, invoice_line_id DESC LIMIT 1)[OFFSET(0)] AS latest
  FROM `{dataset}.orders`
  WHERE order_date >= DATE_SUB(CURRENT_DATE(), INTERVAL 730 DAY)
  GROUP BY item_number, store_number
)
