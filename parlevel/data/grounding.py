"""Policy documents and the item catalog for grounding.

`python -m parlevel.data.grounding render` writes the vendor terms document from the same
simulation that seeds Spanner, so the document and the operating data agree.
`python -m parlevel.data.grounding build` loads the chunks into BigQuery, embeds them and the
catalog with AI.GENERATE_EMBEDDING, builds the catalog vector index and measures recall.
"""

from __future__ import annotations

import os
import re
import sys
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

import yaml

from parlevel import evidence
from parlevel.data import simulate

POLICY_DIR = Path(__file__).resolve().parent / "policies"
VENDOR_TERMS = POLICY_DIR / "vendor-terms.md"
TOP_VENDORS = 30


@dataclass(frozen=True)
class Chunk:
    chunk_id: str
    doc_id: str
    title: str
    section: str
    version: str
    effective_date: str
    label: str
    text: str


def render_vendor_terms(count: int = TOP_VENDORS) -> str:
    lines = [
        "---",
        "doc_id: vendor-terms",
        "title: Vendor Terms for the Thirty Largest Vendors",
        "version: 1.1",
        "effective_date: 2026-08-01",
        "label: synthetic and simulated; vendors are neutral codes, not real companies",
        "---",
        "",
        "# Vendor Terms for the Thirty Largest Vendors",
        "",
        "## Overview",
        "",
        "These terms apply to the thirty largest vendors by purchase value. Vendors are named by",
        "code only. Lead times count calendar days from the order date. Minimum order is in cases per",
        "order across all items from that vendor. Order days are the days the vendor accepts orders.",
        "All values are simulated from a fixed seed for this project.",
        "",
    ]
    for rank in range(1, count + 1):
        code = f"Vendor {rank:03d}"
        t = simulate.vendor_terms(code)
        lines += [
            f"## {code}",
            "",
            f"{code} lead time is {t.lead_time_days} days. Minimum order is {t.min_order_cases} cases.",
            f"{code} accepts orders on {t.order_days.replace(',', ' and ')}.",
            "",
        ]
    return "\n".join(lines)


FRONT_MATTER = re.compile(r"^---\n(?P<meta>.*?)\n---\n(?P<body>.*)$", re.DOTALL)


def chunks_from(path: Path) -> list[Chunk]:
    match = FRONT_MATTER.match(path.read_text(encoding="utf-8"))
    if not match:
        raise ValueError(f"{path.name}: missing front matter")
    meta = yaml.safe_load(match["meta"])
    sections = re.split(r"^## ", match["body"], flags=re.MULTILINE)[1:]
    chunks = []
    for number, section in enumerate(sections, start=1):
        heading, _, text = section.partition("\n")
        chunks.append(
            Chunk(
                chunk_id=f"{meta['doc_id']}#{number}",
                doc_id=str(meta["doc_id"]),
                title=str(meta["title"]),
                section=heading.strip(),
                version=str(meta["version"]),
                effective_date=str(meta["effective_date"]),
                label=str(meta["label"]),
                text=" ".join(text.split()),
            )
        )
    return chunks


def all_chunks() -> list[Chunk]:
    return [c for p in sorted(POLICY_DIR.glob("*.md")) for c in chunks_from(p)]


def build() -> None:
    from google.cloud import bigquery

    from parlevel.config import settings
    from parlevel.data import bq

    cfg = settings()
    client = bigquery.Client(project=cfg.project_id, location=cfg.bq_location)
    chunks = all_chunks()
    job = client.load_table_from_json(
        [asdict(c) for c in chunks],
        f"{cfg.dataset_ref}.policy_docs",
        job_config=bigquery.LoadJobConfig(write_disposition="WRITE_TRUNCATE", autodetect=True),
    )
    job.result()
    timings: dict[str, float] = {}
    endpoint, tried = pick_embedding_endpoint(client, cfg.dataset_ref)
    print(f"embedding endpoint {endpoint}; tried {tried}")
    for name in ("g02_policy_chunks", "g03_catalog", "g04_catalog_index"):
        started = time.monotonic()
        bq.run(name)
        timings[name] = round(time.monotonic() - started, 1)
        print(f"{name}: {timings[name]} s")
    index_state = wait_for_index(client, cfg.dataset_ref)
    recall = bq.rows("g05_catalog_recall")[0]
    sample = bq.rows("q_search_policy", {"query_text": "how much safety stock for a fast moving item"})
    counts = {
        "policy_chunks": next(
            iter(client.query(f"SELECT COUNT(*) FROM `{cfg.dataset_ref}.policy_chunks`").result())
        )[0],
        "catalog_items": next(
            iter(client.query(f"SELECT COUNT(*) FROM `{cfg.dataset_ref}.catalog`").result())
        )[0],
    }
    print(counts, recall, index_state)
    evidence.record(
        "vector_search_bq",
        status="ran_on_gcp",
        raw_name="bq-grounding.json",
        raw_payload={
            "counts": counts,
            "recall": recall,
            "index": index_state,
            "timings_s": timings,
            "sample_question": "how much safety stock for a fast moving item",
            "sample_passages": [{k: r[k] for k in ("chunk_id", "section", "distance")} for r in sample],
        },
        numbers={
            **counts,
            "catalog_recall_at_10": recall["recall_at_10"],
            "top_policy_hit": sample[0]["chunk_id"] if sample else None,
        },
        resources=[f"{cfg.dataset_ref}.policy_chunks", f"{cfg.dataset_ref}.catalog"],
        workflow_run=os.environ.get("PARLEVEL_WORKFLOW_RUN"),
    )


ENDPOINTS = ("gemini-embedding-001", "text-embedding-005", "gemini-embedding-2")


def pick_embedding_endpoint(client: Any, dataset_ref: str) -> tuple[str, list[dict[str, str]]]:
    """Create the remote model with the first endpoint that answers a 768 dimension query."""
    from parlevel.data import bq

    tried: list[dict[str, str]] = []
    for endpoint in ENDPOINTS:
        os.environ["PARLEVEL_EMBEDDING_ENDPOINT"] = endpoint
        try:
            bq.run("g01_embedding_model")
            probe = (
                "SELECT ARRAY_LENGTH(embedding) AS dims FROM AI.GENERATE_EMBEDDING("
                f"MODEL `{dataset_ref}.embedding_model`, (SELECT 'reorder point' AS content), "
                "STRUCT('RETRIEVAL_QUERY' AS task_type, 768 AS output_dimensionality))"
            )
            dims = next(iter(client.query(probe).result()))[0]
            if dims == 768:
                tried.append({"endpoint": endpoint, "result": "ok"})
                return endpoint, tried
            tried.append({"endpoint": endpoint, "result": f"dims {dims}"})
        except Exception as exc:  # noqa: BLE001  record and try the next endpoint
            tried.append({"endpoint": endpoint, "result": str(exc)[:300]})
    raise RuntimeError(f"no embedding endpoint worked: {tried}")


def wait_for_index(client: Any, dataset_ref: str, timeout_s: int = 900) -> dict[str, Any]:
    project, dataset = dataset_ref.split(".")
    sql = (
        "SELECT index_status, coverage_percentage "
        f"FROM `{project}.{dataset}.INFORMATION_SCHEMA.VECTOR_INDEXES` "
        "WHERE index_name = 'catalog_embedding_idx'"
    )
    deadline = time.monotonic() + timeout_s
    state: dict[str, Any] = {}
    while time.monotonic() < deadline:
        rows = list(client.query(sql).result())
        if rows:
            state = {"status": rows[0][0], "coverage_percentage": rows[0][1]}
            if state["status"] == "ACTIVE" and (state["coverage_percentage"] or 0) >= 100:
                return state
        time.sleep(20)
    return state


def main(argv: list[str]) -> int:
    if argv == ["render"]:
        VENDOR_TERMS.write_text(render_vendor_terms() + "\n", encoding="utf-8")
        print(f"wrote {VENDOR_TERMS}")
        return 0
    if argv == ["build"]:
        build()
        return 0
    print("usage: python -m parlevel.data.grounding render|build")
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
