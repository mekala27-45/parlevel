-- name: m01_memory_corpus
-- purpose: the rows for the AlloyDB memory: catalog, policy chunks, older items and synthetic planner notes, with embeddings
-- inputs: none
-- partition_filter: none, reads small tables
-- expected_bytes: 150000000
-- max_bytes: 1073741824
-- dry_run: skip
-- dry_run_reason: creates a table
CREATE OR REPLACE TABLE `{dataset}.memory_corpus`
OPTIONS (labels = [("app", "parlevel")], description = "Rows loaded into the AlloyDB memory. Notes are synthetic.")
AS
WITH new_text AS (
  -- Items the catalog does not hold yet (no order in the last two years).
  SELECT CONCAT("item-", i.item_number) AS id, "item" AS kind, i.item_number, i.vendor_code, FALSE AS synthetic,
    CONCAT(IFNULL(i.item_name, ""), ". ", IFNULL(i.category, ""), ". ", i.vendor_code, ". ",
           CAST(i.bottle_ml AS STRING), " ml, ", CAST(i.pack AS STRING), " bottles per case") AS content
  FROM `{dataset}.items` AS i
  WHERE i.item_number NOT IN (SELECT item_number FROM `{dataset}.catalog`)
  UNION ALL
  -- Synthetic planner notes, labeled as such, so the index has a realistic mix of short texts.
  SELECT
    CONCAT("note-", CAST(n AS STRING)) AS id, "note" AS kind, i.item_number, i.vendor_code, TRUE AS synthetic,
    CONCAT("Synthetic planner note. ",
      CASE MOD(n, 5)
        WHEN 0 THEN CONCAT(i.item_name, " from ", i.vendor_code, " arrived late twice this quarter, so hold one extra week of cover.")
        WHEN 1 THEN CONCAT("Store demand for ", i.item_name, " rises before holidays, so check the holiday rule before ordering.")
        WHEN 2 THEN CONCAT(i.item_name, " ships in cases of ", CAST(i.pack AS STRING), ", so round orders up to the case pack.")
        WHEN 3 THEN CONCAT("Rejected a draft for ", i.item_name, " because open orders already covered four weeks.")
        ELSE CONCAT("Approved a draft for ", i.item_name, " from ", i.vendor_code, " after a stockout risk signal above 0.8.")
      END) AS content
  FROM UNNEST(GENERATE_ARRAY(1, 5000)) AS n
  JOIN (SELECT item_number, item_name, vendor_code, pack, ROW_NUMBER() OVER (ORDER BY item_number) AS rn
        FROM `{dataset}.catalog`) AS i
    ON i.rn = MOD(n * 7919, 5000) + 1
),
embedded AS (
  SELECT id, kind, item_number, vendor_code, synthetic, content AS text, embedding
  FROM AI.GENERATE_EMBEDDING(
    MODEL `{dataset}.embedding_model`,
    (SELECT * FROM new_text),
    STRUCT("RETRIEVAL_DOCUMENT" AS task_type, 768 AS output_dimensionality)
  )
  WHERE ARRAY_LENGTH(embedding) > 0
)
SELECT * FROM embedded
UNION ALL
SELECT CONCAT("catalog-", item_number), "catalog", item_number, vendor_code, FALSE, text, embedding
FROM `{dataset}.catalog`
UNION ALL
SELECT CONCAT("policy-", chunk_id), "policy", CAST(NULL AS STRING), CAST(NULL AS STRING), FALSE, text, embedding
FROM `{dataset}.policy_chunks`
