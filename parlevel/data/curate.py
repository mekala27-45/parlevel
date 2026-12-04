"""Curate the public Iowa order history into our own BigQuery dataset.

Runs the c* named queries in order, then the v* views, then records the quality counts
in an evidence file. Every row left out lands in the quarantine table with a reason, and
the run fails if curated rows plus quarantined rows do not add up to the source rows.
"""

from __future__ import annotations

import os
import time
from typing import Any

from parlevel import evidence
from parlevel.config import settings
from parlevel.data import bq

STEPS = [
    "c01_vendor_map",
    "c02_orders",
    "c03_quarantine",
    "c04_items",
    "c05_stores",
    "c06_vendors",
    "c07_calendar",
    "c09_data_window",
    "v01_latest_order_per_item_store",
    "v02_item_rolling_7d",
]


def source_schema() -> list[dict[str, str]]:
    from google.cloud import bigquery

    client = bigquery.Client(project=settings().project_id)
    table = client.get_table("bigquery-public-data.iowa_liquor_sales.sales")
    return [{"name": f.name, "type": f.field_type} for f in table.schema] + [
        {"name": "_num_rows", "type": str(table.num_rows)}
    ]


DATASETS = {
    "": "Parlevel personal project: curated public order data, features and grounding tables.",
    "_test": "Parlevel SQL tests on small fixture tables.",
    "_private": "Private: the real vendor to neutral code mapping. Not shared with any runtime.",
}


def ensure_datasets() -> None:
    from google.cloud import bigquery

    cfg = settings()
    client = bigquery.Client(project=cfg.project_id)
    for suffix, description in DATASETS.items():
        ds = bigquery.Dataset(f"{cfg.dataset_ref}{suffix}")
        ds.location = cfg.bq_location
        ds.labels = {"app": "parlevel"}
        ds.description = description
        client.create_dataset(ds, exists_ok=True)


def reconcile(counts: dict[str, Any]) -> dict[str, Any]:
    """Every source row is either curated or quarantined, never lost."""
    quarantined = sum(int(r["n"]) for r in counts.get("quarantine_by_reason") or [])
    source = int(counts["source_rows"])
    curated = int(counts["curated_rows"])
    return {
        "source_rows": source,
        "curated_rows": curated,
        "quarantined_rows": quarantined,
        "unaccounted_rows": source - curated - quarantined,
    }


def main() -> None:
    cfg = settings()
    ensure_datasets()
    timings: dict[str, Any] = {}
    for name in STEPS:
        started = time.monotonic()
        job = bq.run(name)
        timings[name] = {
            "seconds": round(time.monotonic() - started, 1),
            "bytes_processed": int(job.total_bytes_processed or 0),
            "bytes_billed": int(job.total_bytes_billed or 0),
        }
        print(f"{name}: {timings[name]}")
    counts = bq.rows("c08_quality_counts")[0]
    balance = reconcile(counts)
    print(f"quality: {counts}")
    print(f"balance: {balance}")
    evidence.record(
        "bq_curation",
        status="ran_on_gcp",
        raw_name="bq-curation.json",
        raw_payload={
            "source_schema": source_schema(),
            "quality_counts": counts,
            "balance": balance,
            "steps": timings,
        },
        numbers={
            "curated_rows": balance["curated_rows"],
            "quarantined_rows": balance["quarantined_rows"],
            "unaccounted_rows": balance["unaccounted_rows"],
            "stores": counts["stores"],
            "items": counts["items"],
            "vendors": counts["vendors"],
        },
        resources=[f"{cfg.dataset_ref}.{t}" for t in ("orders", "quarantine", "items", "stores", "vendors")],
        workflow_run=os.environ.get("PARLEVEL_WORKFLOW_RUN"),
    )
    if balance["unaccounted_rows"] != 0:
        raise SystemExit(f"rows lost in curation: {balance}")


if __name__ == "__main__":
    main()
