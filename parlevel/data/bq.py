"""Named BigQuery queries with a byte limit on every job.

Each file in parlevel/data/sql holds one statement and a header:

    -- name: demand_history
    -- purpose: weekly cases for one item
    -- inputs: item_number STRING, weeks INT64
    -- partition_filter: order_month >= start of the window
    -- expected_bytes: 50000000
    -- max_bytes: 200000000

`{dataset}`, `{private}` and `{project}` in the statement are replaced with configured
identifiers before the query runs. Values from callers are always query parameters.
"""

from __future__ import annotations

import argparse
import datetime as dt
import functools
import os
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from parlevel.config import Settings, settings

SQL_DIR = Path(__file__).resolve().parent / "sql"
HEADER_RE = re.compile(r"^--\s*(?P<key>[a-z_]+):\s*(?P<value>.*)$")
REQUIRED_KEYS = ("name", "purpose", "inputs", "partition_filter", "expected_bytes", "max_bytes")
MIN_MAX_BYTES = 10 * 1024**2  # BigQuery bills at least 10 MB per table read
HARD_MAX_BYTES = 20 * 1024**3  # no single query in this project may scan more than 20 GiB


@dataclass(frozen=True)
class NamedQuery:
    name: str
    purpose: str
    inputs: str
    partition_filter: str
    expected_bytes: int
    max_bytes: int
    statement: str
    path: Path
    extra: dict[str, str] = field(default_factory=dict)

    def render(self, cfg: Settings | None = None) -> str:
        cfg = cfg or settings()
        return (
            self.statement.replace("{project}", cfg.project_id)
            .replace("{dataset}", cfg.dataset_ref)
            .replace("{test_dataset}", f"{cfg.dataset_ref}_test")
            .replace("{private}", f"{cfg.dataset_ref}_private")
            .replace("{embedding_endpoint}", cfg.embedding_endpoint)
        )


def parse(path: Path) -> NamedQuery:
    header: dict[str, str] = {}
    body: list[str] = []
    in_header = True
    for line in path.read_text(encoding="utf-8").splitlines():
        match = HEADER_RE.match(line) if in_header else None
        if match:
            header[match["key"]] = match["value"].strip()
            continue
        if line.strip() and not line.startswith("--"):
            in_header = False
        if not in_header:
            body.append(line)
    missing = [k for k in REQUIRED_KEYS if k not in header]
    if missing:
        raise ValueError(f"{path.name}: header is missing {missing}")
    if header["name"] != path.stem:
        raise ValueError(f"{path.name}: header name {header['name']} does not match the file")
    statement = "\n".join(body).strip()
    if statement.rstrip(";").count(";") > 0:
        raise ValueError(f"{path.name}: one statement per file")
    extra = {k: v for k, v in header.items() if k not in REQUIRED_KEYS}
    return NamedQuery(
        name=header["name"],
        purpose=header["purpose"],
        inputs=header["inputs"],
        partition_filter=header["partition_filter"],
        expected_bytes=int(header["expected_bytes"]),
        max_bytes=max(int(header["max_bytes"]), MIN_MAX_BYTES),
        statement=statement,
        path=path,
        extra=extra,
    )


def load_all(sql_dir: Path = SQL_DIR) -> dict[str, NamedQuery]:
    return {q.name: q for q in (parse(p) for p in sorted(sql_dir.glob("*.sql")))}


def _param_type(value: Any) -> str:
    if isinstance(value, dt.date):
        return "DATE"
    if isinstance(value, bool):
        return "BOOL"
    if isinstance(value, int):
        return "INT64"
    if isinstance(value, float):
        return "FLOAT64"
    return "STRING"


@functools.cache
def as_of_date() -> dt.date:
    """The planner's today: the day after the last order in the data."""
    from google.cloud import bigquery

    if os.environ.get("PARLEVEL_AS_OF"):
        return dt.date.fromisoformat(os.environ["PARLEVEL_AS_OF"])
    cfg = settings()
    client = bigquery.Client(project=cfg.project_id, location=cfg.bq_location)
    row = next(iter(client.query(f"SELECT as_of_date FROM `{cfg.dataset_ref}.data_window`").result()))
    return row[0]  # type: ignore[no-any-return]


def run(name: str, params: dict[str, Any] | None = None, *, dry_run: bool = False) -> Any:
    """Run a named query with its byte ceiling. Returns the finished job."""
    from google.cloud import bigquery

    cfg = settings()
    query = load_all()[name]
    params = dict(params or {})
    if "@as_of" in query.statement and "as_of" not in params:
        params["as_of"] = as_of_date()
    if query.max_bytes > HARD_MAX_BYTES:
        raise ValueError(f"{name}: max_bytes {query.max_bytes:,} is above the hard cap")
    ceiling = query.max_bytes
    job_config = bigquery.QueryJobConfig(
        maximum_bytes_billed=ceiling,
        dry_run=dry_run,
        use_query_cache=not dry_run,
        labels={"app": "parlevel", "query": name.replace("_", "-")},
        query_parameters=[bigquery.ScalarQueryParameter(k, _param_type(v), v) for k, v in params.items()],
    )
    client = bigquery.Client(project=cfg.project_id, location=cfg.bq_location)
    job = client.query(query.render(cfg), job_config=job_config)
    if not dry_run:
        job.result()
    return job


def rows(name: str, params: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    job = run(name, params)
    return [dict(r.items()) for r in job.result()]


DRY_RUN_PARAMS: dict[str, Any] = {
    "item_number": "11788",
    "weeks": 12,
    "category": "VODKA",
    "vendor_code": "Vendor 001",
    "store_number": "2633",
    "limit": 10,
    "query_text": "holiday receiving rules",
    "top_k": 5,
}


def dry_run_all(record: bool = False) -> int:
    """Dry run every named query that reads curated tables, and compare with its header."""
    failures = 0
    results: list[dict[str, Any]] = []
    for name, query in load_all().items():
        if query.extra.get("dry_run") == "skip":
            print(f"skip   {name}: {query.extra.get('dry_run_reason', '')}")
            results.append({"name": name, "skipped": query.extra.get("dry_run_reason", "")})
            continue
        wanted = set(re.findall(r"@([a-z_]+)", query.statement))
        params = {k: v for k, v in DRY_RUN_PARAMS.items() if k in wanted}
        job = run(name, params, dry_run=True)
        processed = int(job.total_bytes_processed or 0)
        ok = processed <= query.expected_bytes
        failures += 0 if ok else 1
        results.append(
            {
                "name": name,
                "bytes": processed,
                "expected": query.expected_bytes,
                "ceiling": query.max_bytes,
                "ok": ok,
            }
        )
        print(f"{'ok' if ok else 'OVER':6} {name}: {processed:,} bytes, header {query.expected_bytes:,}")
    if record:
        from parlevel import evidence

        checked = [r for r in results if "bytes" in r]
        evidence.record(
            "bq_cost_guard",
            status="ran_on_gcp",
            raw_name="bq-dry-run.json",
            raw_payload={"results": results, "hard_max_bytes": HARD_MAX_BYTES},
            numbers={
                "queries_dry_run": len(checked),
                "queries_skipped": len(results) - len(checked),
                "over_header": failures,
                "largest_bytes": max((r["bytes"] for r in checked), default=0),
                "hard_max_bytes": HARD_MAX_BYTES,
            },
            workflow_run=os.environ.get("PARLEVEL_WORKFLOW_RUN"),
            note="Every job sets maximum bytes billed from its header. CI dry runs every reading query on "
            "each push to main and fails when one reads more than its header says.",
        )
    return 1 if failures else 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=["dry-run-all", "list"])
    parser.add_argument("--record", action="store_true")
    args = parser.parse_args(argv)
    if args.command == "list":
        for name, q in load_all().items():
            print(f"{name}: {q.purpose} (expected {q.expected_bytes:,} bytes)")
        return 0
    return dry_run_all(record=args.record)


if __name__ == "__main__":
    sys.exit(main())
