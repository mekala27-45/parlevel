-- name: q_search_catalog
-- purpose: items closest to a description, through the vector index
-- inputs: query_text STRING
-- partition_filter: none
-- expected_bytes: 60000000
-- max_bytes: 209715200
SELECT base.item_number, base.item_name, base.category, base.vendor_code, ROUND(distance, 4) AS distance
FROM VECTOR_SEARCH(
  TABLE `{dataset}.catalog`, "embedding",
  (
    SELECT embedding FROM AI.GENERATE_EMBEDDING(
      MODEL `{dataset}.embedding_model`,
      (SELECT @query_text AS content),
      STRUCT("RETRIEVAL_QUERY" AS task_type, 768 AS output_dimensionality)
    )
  ),
  top_k => 10, distance_type => "COSINE", options => '{"fraction_lists_to_search": 0.05}'
)
ORDER BY distance
