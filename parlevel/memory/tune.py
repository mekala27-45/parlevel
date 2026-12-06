"""AlloyDB memory: load, ScaNN tuning, the cache, BigQuery against AlloyDB, and decision recall.

python -m parlevel.memory.tune    run from the ops workflow after infra/up.sh memory

Connection: the AlloyDB Python connector over the instance's public IP, with IAM sign in as the
deployer identity. The connector encrypts the link and checks the identity, so no password and
no allow list of addresses is needed. Agent Runtime does not connect yet (see the README).
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import random
import re
import statistics
import sys
import time
from typing import Any

from parlevel import evidence
from parlevel.config import settings

NUM_LEAVES = 150  # about the square root of the row count
# scann.num_leaves_to_search. The first run tried 1, 5 and 15; 15 reached recall 0.943, short of
# the 0.95 target, so the second run adds 30 and 60.
SETTINGS_TO_TRY = (1, 5, 15, 30, 60)
RECALL_TARGET = 0.95
QUERIES_FROM_DOCS = 40
SEED = 20261205


# ---------- connection ----------


def connect() -> Any:
    from google.cloud.alloydbconnector import Connector

    cfg = settings()
    uri = (
        f"projects/{cfg.project_id}/locations/{cfg.region}/clusters/"
        f"{os.environ.get('PARLEVEL_ALLOYDB_CLUSTER', 'parlevel-trial')}/instances/"
        f"{os.environ.get('PARLEVEL_ALLOYDB_INSTANCE', 'parlevel-primary')}"
    )
    user = f"parlevel-deployer@{cfg.project_id}.iam"
    connector = Connector()
    conn = connector.connect(uri, "pg8000", user=user, db="postgres", enable_iam_auth=True, ip_type="PUBLIC")
    conn.autocommit = True
    return conn


SCHEMA = [
    "CREATE EXTENSION IF NOT EXISTS vector",
    "CREATE EXTENSION IF NOT EXISTS alloydb_scann",
    """CREATE TABLE IF NOT EXISTS memory_docs (
         id TEXT PRIMARY KEY, kind TEXT NOT NULL, item_number TEXT, vendor_code TEXT,
         synthetic BOOLEAN NOT NULL, text TEXT NOT NULL, source_version TEXT NOT NULL,
         embedding vector(768) NOT NULL)""",
    """CREATE TABLE IF NOT EXISTS decisions (
         order_id TEXT NOT NULL, decided_at TIMESTAMPTZ NOT NULL, item_number TEXT, vendor_code TEXT,
         decision TEXT NOT NULL, reason TEXT, outcome TEXT, source_version TEXT NOT NULL,
         text TEXT NOT NULL, embedding vector(768) NOT NULL, PRIMARY KEY (order_id, decided_at))""",
    """CREATE TABLE IF NOT EXISTS memory_cache (
         cache_key TEXT PRIMARY KEY, source_version TEXT NOT NULL, result JSONB NOT NULL,
         created_at TIMESTAMPTZ NOT NULL DEFAULT now())""",
]


def vec(values: Any) -> str:
    return "[" + ",".join(f"{float(v):.7g}" for v in values) + "]"


# ---------- load ----------


def load_corpus(conn: Any, source_version: str) -> int:
    from google.cloud import bigquery

    from parlevel.data import bq

    cfg = settings()
    bq.run("m01_memory_corpus")
    client = bigquery.Client(project=cfg.project_id)
    rows = client.list_rows(f"{cfg.dataset_ref}.memory_corpus", page_size=2000)
    cur = conn.cursor()
    cur.execute("TRUNCATE memory_docs")
    batch: list[Any] = []
    loaded = 0

    def flush() -> None:
        nonlocal loaded
        if not batch:
            return
        placeholders = ",".join(["(%s,%s,%s,%s,%s,%s,%s,%s::vector)"] * (len(batch) // 8))
        cur.execute(
            "INSERT INTO memory_docs (id, kind, item_number, vendor_code, synthetic, text, source_version, embedding) "
            f"VALUES {placeholders} ON CONFLICT (id) DO NOTHING",
            batch,
        )
        loaded += len(batch) // 8
        batch.clear()

    for r in rows:
        batch.extend(
            [
                r["id"],
                r["kind"],
                r["item_number"],
                r["vendor_code"],
                r["synthetic"],
                r["text"],
                source_version,
                vec(r["embedding"]),
            ]
        )
        if len(batch) >= 8 * 400:
            flush()
    flush()
    cur.execute("ANALYZE memory_docs")
    return loaded


# ---------- search ----------


def search(cur: Any, query: str, k: int = 10, kind: str | None = None) -> list[str]:
    where = "WHERE kind = %s " if kind else ""
    params: list[Any] = [kind] if kind else []
    cur.execute(
        f"SELECT id FROM memory_docs {where}ORDER BY embedding <=> %s::vector LIMIT {k}", [*params, query]
    )
    return [r[0] for r in cur.fetchall()]


def server_ms(cur: Any, query: str, k: int = 10) -> float:
    cur.execute(
        f"EXPLAIN (ANALYZE, FORMAT JSON) SELECT id FROM memory_docs ORDER BY embedding <=> %s::vector LIMIT {k}",
        [query],
    )
    plan = cur.fetchone()[0]
    plan = json.loads(plan) if isinstance(plan, str) else plan
    return float(plan[0]["Execution Time"])


def uses_index(cur: Any, query: str) -> bool:
    cur.execute("EXPLAIN SELECT id FROM memory_docs ORDER BY embedding <=> %s::vector LIMIT 10", [query])
    return "scann" in " ".join(str(r[0]) for r in cur.fetchall()).lower()


def percentile(values: list[float], p: float) -> float:
    ordered = sorted(values)
    return round(ordered[min(len(ordered) - 1, round(p / 100 * (len(ordered) - 1)))], 3)


def tune(conn: Any, queries: list[str]) -> dict[str, Any]:
    cur = conn.cursor()
    cur.execute("DROP INDEX IF EXISTS memory_docs_scann")
    cur.execute("SET enable_indexscan = off")
    exact = [search(cur, q) for q in queries]
    exact_ms = [server_ms(cur, q) for q in queries]
    started = time.monotonic()
    cur.execute(
        f"CREATE INDEX memory_docs_scann ON memory_docs USING scann (embedding cosine) WITH (num_leaves = {NUM_LEAVES})"
    )
    build_seconds = round(time.monotonic() - started, 1)
    cur.execute("SET enable_indexscan = on")
    table: list[dict[str, Any]] = [
        {
            "setting": "exact (no index)",
            "recall_at_10": 1.0,
            "p50_ms": percentile(exact_ms, 50),
            "p95_ms": percentile(exact_ms, 95),
        }
    ]
    for leaves in SETTINGS_TO_TRY:
        cur.execute(f"SET scann.num_leaves_to_search = {leaves}")
        found = [search(cur, q) for q in queries]
        recall = statistics.mean(len(set(f) & set(e)) / len(e) for f, e in zip(found, exact, strict=True))
        times = [server_ms(cur, q) for q in queries]
        table.append(
            {
                "setting": f"scann num_leaves_to_search={leaves}",
                "leaves": leaves,
                "recall_at_10": round(recall, 3),
                "p50_ms": percentile(times, 50),
                "p95_ms": percentile(times, 95),
                "index_used": uses_index(cur, queries[0]),
            }
        )
    passing = [r for r in table[1:] if r["recall_at_10"] >= RECALL_TARGET]
    chosen = (
        min(passing, key=lambda r: r["p50_ms"])
        if passing
        else max(table[1:], key=lambda r: r["recall_at_10"])
    )
    return {
        "num_leaves": NUM_LEAVES,
        "index_build_seconds": build_seconds,
        "table": table,
        "chosen": chosen,
        "met_target": bool(passing),
        "queries": len(queries),
    }


# ---------- queries ----------


def golden_question_embeddings() -> list[tuple[str, str]]:
    from google.cloud import bigquery

    from parlevel.evals import runner

    cfg = settings()
    questions = [q["question"] for q in runner.load_golden()["questions"]]
    sql = f"""
      SELECT content, embedding FROM AI.GENERATE_EMBEDDING(
        MODEL `{cfg.dataset_ref}.embedding_model`,
        (SELECT q AS content FROM UNNEST(@questions) AS q),
        STRUCT("RETRIEVAL_QUERY" AS task_type, 768 AS output_dimensionality))
      WHERE ARRAY_LENGTH(embedding) > 0
    """
    job = bigquery.Client(project=cfg.project_id).query(
        sql,
        job_config=bigquery.QueryJobConfig(
            maximum_bytes_billed=100 * 1024**2,
            query_parameters=[bigquery.ArrayQueryParameter("questions", "STRING", questions)],
        ),
    )
    return [(r["content"], vec(r["embedding"])) for r in job.result()]


def doc_queries(cur: Any) -> list[str]:
    cur.execute(
        f"SELECT embedding::text FROM memory_docs ORDER BY md5(id || '{SEED}') LIMIT {QUERIES_FROM_DOCS}"
    )
    return [r[0] for r in cur.fetchall()]


# ---------- cache ----------


def normalize(text: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9 ]", " ", text.lower())).strip()


def cache_key(text: str, kind: str | None, source_version: str) -> str:
    return hashlib.sha256(f"{normalize(text)}|{kind or ''}|{source_version}".encode()).hexdigest()


def embed_query(text: str) -> str:
    from google import genai
    from google.genai import types

    cfg = settings()
    client = genai.Client(vertexai=True, project=cfg.project_id, location=cfg.region)
    out = client.models.embed_content(
        model=cfg.embedding_endpoint,
        contents=text,
        config=types.EmbedContentConfig(output_dimensionality=768, task_type="RETRIEVAL_QUERY"),
    )
    return vec(out.embeddings[0].values)  # type: ignore[index]


def cached_search(cur: Any, text: str, kind: str | None, source_version: str) -> tuple[list[str], bool]:
    key = cache_key(text, kind, source_version)
    cur.execute(
        "SELECT result FROM memory_cache WHERE cache_key = %s AND source_version = %s", [key, source_version]
    )
    hit = cur.fetchone()
    if hit:
        value = hit[0]
        return (json.loads(value) if isinstance(value, str) else value), True
    ids = search(cur, embed_query(text), kind=kind)
    cur.execute(
        "INSERT INTO memory_cache (cache_key, source_version, result) VALUES (%s, %s, %s::jsonb) "
        "ON CONFLICT (cache_key) DO UPDATE SET result = EXCLUDED.result, created_at = now()",
        [key, source_version, json.dumps(ids)],
    )
    return ids, False


def cache_test(conn: Any, texts: list[str], source_version: str) -> dict[str, Any]:
    cur = conn.cursor()
    cur.execute("TRUNCATE memory_cache")
    without, with_cache, hits = [], [], 0
    for t in texts:
        started = time.monotonic()
        cached_search(cur, t, None, source_version)
        without.append((time.monotonic() - started) * 1000)
    for t in texts:
        started = time.monotonic()
        _, hit = cached_search(cur, t, None, source_version)
        with_cache.append((time.monotonic() - started) * 1000)
        hits += int(hit)
    _, hit_after_change = cached_search(cur, texts[0], None, source_version + "-changed")
    return {
        "queries": len(texts),
        "first_pass_p50_ms": percentile(without, 50),
        "repeat_pass_p50_ms": percentile(with_cache, 50),
        "repeat_hits": hits,
        "hit_after_source_version_change": hit_after_change,
        "note": "times are measured from the workflow runner and include the network round trip; "
        "a miss includes the embedding call and the search",
    }


# ---------- BigQuery against AlloyDB ----------


def bigquery_vs_alloydb(conn: Any, queries: list[str]) -> dict[str, Any]:
    from google.cloud import bigquery

    cfg = settings()
    client = bigquery.Client(project=cfg.project_id)
    cur = conn.cursor()
    bq_ms, bq_bytes, al_ms = [], [], []
    for q in queries:
        values = [float(x) for x in q.strip("[]").split(",")]
        sql = f"""
          SELECT base.id FROM VECTOR_SEARCH(TABLE `{cfg.dataset_ref}.memory_corpus`, "embedding",
            (SELECT @q AS embedding), top_k => 10, distance_type => "COSINE")
        """
        started = time.monotonic()
        job = client.query(
            sql,
            job_config=bigquery.QueryJobConfig(
                use_query_cache=False,
                maximum_bytes_billed=1024**3,
                query_parameters=[bigquery.ArrayQueryParameter("q", "FLOAT64", values)],
            ),
        )
        list(job.result())
        bq_ms.append((time.monotonic() - started) * 1000)
        bq_bytes.append(int(job.total_bytes_billed or 0))
        started = time.monotonic()
        search(cur, q)
        al_ms.append((time.monotonic() - started) * 1000)
    return {
        "queries": len(queries),
        "bigquery_p50_ms": percentile(bq_ms, 50),
        "bigquery_bytes_billed_per_query": int(statistics.mean(bq_bytes)),
        "alloydb_p50_ms": percentile(al_ms, 50),
        "note": "both measured from the workflow runner, end to end; BigQuery searched the same rows "
        "without an index, AlloyDB used the chosen ScaNN setting",
    }


# ---------- decisions ----------


def load_decisions(conn: Any, source_version: str) -> dict[str, Any]:
    """The approvals the planner made in the approval demo become decision memory rows."""
    from google.cloud import spanner

    cfg = settings()
    db = spanner.Client(project=cfg.project_id).instance(cfg.spanner_instance).database(cfg.spanner_database)  # type: ignore[no-untyped-call]
    with db.snapshot() as snap:
        rows = list(
            snap.execute_sql(
                "SELECT a.OrderId, a.DecidedAt, o.ItemNumber, o.VendorCode, a.Decision, a.Reason, o.Cases, i.ItemName "
                "FROM ApprovalLog AS a JOIN PurchaseOrders AS o ON o.OrderId = a.OrderId "
                "JOIN Items AS i ON i.ItemNumber = o.ItemNumber"
            )
        )
    cur = conn.cursor()
    for r in rows:
        text = f"{r[4]} a draft of {r[6]} cases of {r[7]} from {r[3]}. Reason: {r[5] or 'none given'}."
        cur.execute(
            "INSERT INTO decisions (order_id, decided_at, item_number, vendor_code, decision, reason, outcome, "
            "source_version, text, embedding) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s::vector) "
            "ON CONFLICT (order_id, decided_at) DO NOTHING",
            [r[0], r[1], r[2], r[3], r[4], r[5], "not yet known", source_version, text, embed_query(text)],
        )
    recall_for = rows[0][7] if rows else "a whiskey"
    question = f"Should I order more {recall_for}? What did we decide last time?"
    cur.execute(
        "SELECT order_id, decision, text FROM decisions ORDER BY embedding <=> %s::vector LIMIT 3",
        [embed_query(question)],
    )
    recalled = [{"order_id": a, "decision": b, "text": c} for a, b, c in cur.fetchall()]
    return {"decisions_written": len(rows), "recall_question": question, "recalled": recalled}


def main() -> int:
    cfg = settings()
    source_version = f"bq-{dt.date.today().isoformat()}"
    conn = connect()
    cur = conn.cursor()
    for statement in SCHEMA:
        cur.execute(statement)
    cur.execute("SELECT count(*) FROM memory_docs")
    existing = int(cur.fetchone()[0])
    # A second tuning run reuses the rows already loaded; their embeddings cost money to make.
    loaded = existing if existing >= 20000 else load_corpus(conn, source_version)
    golden = golden_question_embeddings()
    queries = [q for _, q in golden] + doc_queries(cur)
    random.Random(SEED).shuffle(queries)  # noqa: S311  a seeded order, not a secret
    tuned = tune(conn, queries)
    cur.execute(f"SET scann.num_leaves_to_search = {tuned['chosen'].get('leaves', 15)}")
    cache = cache_test(conn, [t for t, _ in golden[:20]], source_version)
    versus = bigquery_vs_alloydb(conn, queries[:8])
    decisions = load_decisions(conn, source_version)
    out = {
        "rows_loaded": loaded,
        "source_version": source_version,
        "scann": tuned,
        "cache": cache,
        "bigquery_vs_alloydb": versus,
        "decisions": decisions,
    }
    print(json.dumps(out, indent=2, default=str))
    chosen = tuned["chosen"]
    evidence.record(
        "alloydb_memory",
        status="ran_on_gcp",
        raw_name=f"alloydb-memory-{int(time.time())}.json",
        raw_payload=out,
        numbers={
            "rows_loaded": loaded,
            "queries": tuned["queries"],
            "chosen_setting": chosen["setting"],
            "chosen_recall_at_10": chosen["recall_at_10"],
            "chosen_p50_ms": chosen["p50_ms"],
            "exact_p50_ms": tuned["table"][0]["p50_ms"],
            "cache_repeat_p50_ms": cache["repeat_pass_p50_ms"],
            "cache_first_p50_ms": cache["first_pass_p50_ms"],
            "decisions_written": decisions["decisions_written"],
        },
        resources=[f"projects/{cfg.project_id}/locations/{cfg.region}/clusters/parlevel-trial"],
        workflow_run=os.environ.get("PARLEVEL_WORKFLOW_RUN"),
        note="Measured from the workflow runner. The order drafter on Agent Runtime does not read this memory "
        "yet: its identity has no AlloyDB role, and granting one needs the project owner.",
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
