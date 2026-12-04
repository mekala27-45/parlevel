-- name: g02_policy_chunks
-- purpose: policy chunks with embeddings, built from the loaded policy_docs table
-- inputs: none
-- partition_filter: none, small table
-- expected_bytes: 20971520
-- max_bytes: 104857600
-- dry_run: skip
-- dry_run_reason: creates a table
CREATE OR REPLACE TABLE `{dataset}.policy_chunks`
OPTIONS (labels = [("app", "parlevel")], description = "Synthetic policy documents, chunked, with embeddings.")
AS
SELECT
  chunk_id, doc_id, title, section, version, effective_date, label, content AS text, embedding,
  JSON_VALUE(statistics, "$.token_count") AS token_count
FROM AI.GENERATE_EMBEDDING(
  MODEL `{dataset}.embedding_model`,
  (SELECT *, CONCAT(title, " - ", section, "\n", text) AS content FROM `{dataset}.policy_docs`),
  STRUCT("RETRIEVAL_DOCUMENT" AS task_type, 768 AS output_dimensionality)
)
WHERE ARRAY_LENGTH(embedding) > 0
