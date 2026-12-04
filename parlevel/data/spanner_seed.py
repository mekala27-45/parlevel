"""Seed Spanner with reference rows from BigQuery and simulated stock from a fixed seed."""

from __future__ import annotations

import datetime as dt
import decimal
import os
from collections.abc import Iterable
from typing import Any

from parlevel import evidence
from parlevel.data import simulate

RULE_MODEL = "rule-v0 (cover against lead time, before the demand model)"


def _num(value: Any) -> decimal.Decimal | None:
    return None if value is None else decimal.Decimal(str(round(float(value), 2)))


def seed(db: Any, items: Iterable[dict[str, Any]]) -> dict[str, int]:
    """Write planners, vendors, items, stock positions and rule based risk signals."""
    from google.cloud import spanner

    items = list(items)
    vendors = sorted({str(i["vendor_code"]) for i in items})
    now = dt.datetime.now(dt.UTC)
    terms = {v: simulate.vendor_terms(v) for v in vendors}
    positions = [simulate.stock_position(str(i["item_number"]), float(i["avg_weekly_cases"])) for i in items]
    signals = []
    for item, pos in zip(items, positions, strict=True):
        score, reason = simulate.rule_risk(pos, terms[str(item["vendor_code"])])
        signals.append((pos.item_number, now, score, reason, RULE_MODEL))

    with db.batch() as batch:
        batch.insert_or_update(
            "Planners",
            columns=("PlannerId", "DisplayName", "CategoryGroup"),
            values=[(k, name, group) for k, (name, group) in simulate.PLANNERS.items()],
        )
        batch.insert_or_update(
            "Vendors",
            columns=("VendorCode", "LeadTimeDays", "MinOrderCases", "OrderDays", "Simulated"),
            values=[
                (t.vendor_code, t.lead_time_days, t.min_order_cases, t.order_days, True)
                for t in terms.values()
            ],
        )
    # Mutations per commit are capped, so write the item level tables in chunks.
    for start in range(0, len(items), 400):
        chunk = items[start : start + 400]
        pos_chunk = positions[start : start + 400]
        sig_chunk = signals[start : start + 400]
        with db.batch() as batch:
            batch.insert_or_update(
                "Items",
                columns=(
                    "ItemNumber",
                    "ItemName",
                    "Category",
                    "VendorCode",
                    "PlannerId",
                    "BottlesPerCase",
                    "CasePackMultiple",
                    "UnitCost",
                ),
                values=[
                    (
                        str(i["item_number"]),
                        i.get("item_name"),
                        i.get("category"),
                        str(i["vendor_code"]),
                        simulate.planner_for(i.get("category")),
                        int(i.get("pack") or 12),
                        simulate.case_pack_multiple(str(i["item_number"])),
                        _num(i.get("unit_cost")),
                    )
                    for i in chunk
                ],
            )
            batch.insert_or_update(
                "StockPositions",
                columns=(
                    "ItemNumber",
                    "OnHandCases",
                    "OnOrderCases",
                    "AvgWeeklyCases",
                    "WeeksOfCover",
                    "Simulated",
                    "UpdatedAt",
                ),
                values=[
                    (
                        p.item_number,
                        p.on_hand_cases,
                        p.on_order_cases,
                        p.avg_weekly_cases,
                        p.weeks_of_cover,
                        True,
                        spanner.COMMIT_TIMESTAMP,
                    )
                    for p in pos_chunk
                ],
            )
            batch.insert_or_update(
                "RiskSignals",
                columns=("ItemNumber", "EventTime", "Score", "Reason", "ModelVersion"),
                values=sig_chunk,
            )
    return {
        "planners": len(simulate.PLANNERS),
        "vendors": len(vendors),
        "items": len(items),
        "risk_signals": len(signals),
        "at_risk_over_0_5": sum(1 for s in signals if s[2] > 0.5),
    }


def write_item_planners() -> int:
    """The planner for every item, in BigQuery, so BigQuery tools can filter by planner too."""
    from google.cloud import bigquery

    from parlevel.config import settings

    cfg = settings()
    client = bigquery.Client(project=cfg.project_id, location=cfg.bq_location)
    rows = [
        {"item_number": r[0], "planner_id": simulate.planner_for(r[1])}
        for r in client.query(f"SELECT item_number, category FROM `{cfg.dataset_ref}.items`").result()
    ]
    client.load_table_from_json(
        rows,
        f"{cfg.dataset_ref}.item_planners",
        job_config=bigquery.LoadJobConfig(
            write_disposition="WRITE_TRUNCATE",
            schema=[
                bigquery.SchemaField("item_number", "STRING"),
                bigquery.SchemaField("planner_id", "STRING"),
            ],
        ),
    ).result()
    return len(rows)


def main() -> None:
    from parlevel.config import settings
    from parlevel.data import bq, spanner_db

    cfg = settings()
    items = bq.rows("q_seed_items")
    counts = seed(spanner_db.database(), items)
    counts["item_planners_in_bigquery"] = write_item_planners()
    print(counts)
    evidence.record(
        "spanner_ops",
        status="ran_on_gcp",
        raw_name="spanner-seed.json",
        raw_payload={
            "counts": counts,
            "seed": simulate.SEED,
            "sample_items": items[:5],
            "note": "stock, lead times, minimum orders and case pack multiples are simulated",
        },
        numbers=counts,
        resources=[
            f"projects/{cfg.project_id}/instances/{cfg.spanner_instance}/databases/{cfg.spanner_database}"
        ],
        workflow_run=os.environ.get("PARLEVEL_WORKFLOW_RUN"),
    )


if __name__ == "__main__":
    main()
