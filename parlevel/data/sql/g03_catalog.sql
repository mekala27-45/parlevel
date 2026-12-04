-- name: g03_catalog
-- purpose: item catalog with embeddings of name, category, vendor code and pack
-- inputs: none
-- partition_filter: none, reads the items table
-- expected_bytes: 20000000
-- max_bytes: 104857600
-- dry_run: skip
-- dry_run_reason: creates a table
CREATE OR REPLACE TABLE `{dataset}.catalog`
OPTIONS (labels = [("app", "parlevel")], description = "Item catalog with embeddings for semantic search.")
AS
SELECT item_number, item_name, category, vendor_code, pack, bottle_ml, content AS text, embedding
FROM AI.GENERATE_EMBEDDING(
  MODEL `{dataset}.embedding_model`,
  (
    SELECT item_number, item_name, category, vendor_code, pack, bottle_ml,
      CONCAT(IFNULL(item_name, ""), ". ", IFNULL(category, ""), ". ", vendor_code, ". ",
             CAST(bottle_ml AS STRING), " ml, ", CAST(pack AS STRING), " bottles per case") AS content
    FROM `{dataset}.items`
    WHERE last_order >= DATE_SUB(CURRENT_DATE(), INTERVAL 730 DAY)
  ),
  STRUCT("RETRIEVAL_DOCUMENT" AS task_type, 768 AS output_dimensionality)
)
WHERE ARRAY_LENGTH(embedding) > 0
