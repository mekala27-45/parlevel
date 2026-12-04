-- name: g01_embedding_model
-- purpose: remote embedding model used for policy chunks, the catalog and query text
-- inputs: none
-- partition_filter: none
-- expected_bytes: 0
-- max_bytes: 10485760
-- dry_run: skip
-- dry_run_reason: creates a model
CREATE OR REPLACE MODEL `{dataset}.embedding_model`
REMOTE WITH CONNECTION `{project}.us.parlevel-vertex`
OPTIONS (ENDPOINT = "gemini-embedding-001")
