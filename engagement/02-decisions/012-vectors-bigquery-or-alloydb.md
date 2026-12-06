# 012 Where the vectors live: BigQuery or AlloyDB

Date: 2026-12-05. Measured, not guessed: evidence/runs/alloydb-memory-*.json.

Setup: the same 20,673 rows in both places (catalog, policy chunks, older items, synthetic planner
notes), 768 dimension embeddings from gemini-embedding-001. AlloyDB free trial cluster, 8 vCPU
primary, ScaNN index with 150 leaves. 100 queries: the 60 golden questions plus 40 stored rows.

ScaNN against exact search, server side execution time from EXPLAIN ANALYZE:

| Setting | Recall at 10 | p50 ms | p95 ms |
|---|---|---|---|
| exact, no index | 1.000 | 68.7 | 76.5 |
| num_leaves_to_search 1 | 0.459 | 1.6 | 2.5 |
| num_leaves_to_search 5 | 0.872 | 2.7 | 3.4 |
| num_leaves_to_search 15 | 0.947 | 2.9 | 3.2 |
| num_leaves_to_search 30 | 0.965 | 3.0 | 3.8 |
| num_leaves_to_search 60 | 0.972 | 3.3 | 4.1 |

Kept: 30 leaves to search, the fastest setting at or above recall 0.95. The first run tried only 1,
5 and 15; 15 reached 0.943, so the second run added 30 and 60.

Same search, end to end from the workflow runner, 8 queries:

| Store | p50 ms | Billed per query |
|---|---|---|
| BigQuery VECTOR_SEARCH, no index | 1,563 | 127,926,272 bytes |
| AlloyDB, ScaNN at 30 leaves | 195 | instance hours, not per query |

The AlloyDB figure includes the network round trip from the runner to us-central1; the server
spent about 3 ms of it.

Cache: keyed by the normalized query text, the filter and the source version. 20 golden questions,
asked twice: first pass p50 1,306 ms (embedding call plus search), repeat pass p50 140 ms, 20 of 20
hits. After a source version change the same question missed, as it should.

Answer: vectors that answer a person or an agent while they wait belong in AlloyDB, next to the
rows they describe and behind an index. Vectors used in batch work over large tables, such as
catalog matching or clustering every item, belong in BigQuery, where a query scans what it needs and
no instance runs between jobs. Parlevel keeps policy and catalog search in BigQuery for the agents
today because the Toolbox tools already reach it and the volume is small; decision memory is in
AlloyDB because it is written one row at a time after each decision and read with low latency.

Managed alternative: Memory Bank on Agent Runtime keeps memories per user and scope with no database
to run. It fits conversational memory. Decision memory here is a business record (who decided what,
with which evidence version), which I want in a table I can query and audit, so AlloyDB.

Not done: the order drafter on Agent Runtime does not read this memory yet. Its identity has no
AlloyDB role, and granting a project role needs the project owner. The recall itself ran from the
workflow: the 5 real approvals from the approval demo were written as decision rows and recalled
for a new question about one of the same items.
