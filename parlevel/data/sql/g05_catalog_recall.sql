-- name: g05_catalog_recall
-- purpose: recall at 10 of the indexed catalog search against exact search, on 50 sample items
-- inputs: none
-- partition_filter: none
-- expected_bytes: 3000000000
-- max_bytes: 8000000000
-- dry_run: skip
-- dry_run_reason: measurement, run by the grounding task
WITH sample AS (
  SELECT item_number AS query_item, embedding
  FROM `{dataset}.catalog`
  WHERE MOD(ABS(FARM_FINGERPRINT(item_number)), 1000) < 50
  LIMIT 50
),
indexed AS (
  SELECT query.query_item, base.item_number
  FROM VECTOR_SEARCH(TABLE `{dataset}.catalog`, "embedding", TABLE sample, "embedding",
    top_k => 10, distance_type => "COSINE", options => '{"fraction_lists_to_search": 0.05}')
),
exact AS (
  SELECT query.query_item, base.item_number
  FROM VECTOR_SEARCH(TABLE `{dataset}.catalog`, "embedding", TABLE sample, "embedding",
    top_k => 10, distance_type => "COSINE", options => '{"use_brute_force": true}')
)
SELECT
  COUNT(DISTINCT e.query_item) AS queries,
  ROUND(COUNTIF(i.item_number IS NOT NULL) / COUNT(*), 4) AS recall_at_10
FROM exact AS e
LEFT JOIN indexed AS i USING (query_item, item_number)
