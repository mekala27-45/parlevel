-- name: g04_catalog_index
-- purpose: IVF vector index on the catalog; the policy table is small and searched exactly
-- inputs: none
-- partition_filter: none
-- expected_bytes: 0
-- max_bytes: 104857600
-- dry_run: skip
-- dry_run_reason: creates an index
CREATE VECTOR INDEX IF NOT EXISTS catalog_embedding_idx
ON `{dataset}.catalog`(embedding)
OPTIONS (index_type = "IVF", distance_type = "COSINE", ivf_options = '{"num_lists": 100}')
