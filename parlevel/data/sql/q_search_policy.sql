-- name: q_search_policy
-- purpose: the policy passages closest to a question, exact search because the table is small
-- inputs: query_text STRING
-- partition_filter: none, small table
-- expected_bytes: 5000000
-- max_bytes: 52428800
SELECT
  base.chunk_id, base.doc_id, base.title, base.section, base.version, base.effective_date, base.text,
  ROUND(distance, 4) AS distance
FROM VECTOR_SEARCH(
  TABLE `{dataset}.policy_chunks`, "embedding",
  (
    SELECT embedding FROM AI.GENERATE_EMBEDDING(
      MODEL `{dataset}.embedding_model`,
      (SELECT @query_text AS content),
      STRUCT("RETRIEVAL_QUERY" AS task_type, 768 AS output_dimensionality)
    )
  ),
  top_k => 8, distance_type => "COSINE"
)
ORDER BY distance
LIMIT 8
