"""Approval of draft orders. Application code, never a model tool.

A planner's decision changes the order status and writes one approval log row in the
same Spanner transaction. The log holds a hash of the evidence the planner was shown,
so a later review can tell exactly what the decision was based on.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from typing import Any, Literal

Decision = Literal["APPROVED", "REJECTED"]


class ApprovalError(Exception):
    pass


@dataclass(frozen=True)
class DecisionResult:
    order_id: str
    status: Decision
    evidence_hash: str


def evidence_hash(evidence: dict[str, Any]) -> str:
    canonical = json.dumps(evidence, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(canonical.encode()).hexdigest()


def decide(
    db: Any,
    *,
    order_id: str,
    planner_id: str,
    decision: Decision,
    reason: str,
    evidence_shown: dict[str, Any],
) -> DecisionResult:
    """Approve or reject one draft. Fails if the order is missing, not a draft, or not this planner's."""
    from google.cloud import spanner

    if decision not in ("APPROVED", "REJECTED"):
        raise ApprovalError(f"unknown decision {decision}")
    digest = evidence_hash(evidence_shown)

    def work(txn: Any) -> None:
        rows = list(
            txn.execute_sql(
                "SELECT Status, PlannerId FROM PurchaseOrders WHERE OrderId = @order_id",
                params={"order_id": order_id},
                param_types={"order_id": spanner.param_types.STRING},
            )
        )
        if not rows:
            raise ApprovalError(f"order {order_id} does not exist")
        status, owner = rows[0]
        if owner != planner_id:
            raise ApprovalError(f"order {order_id} belongs to another planner")
        if status != "DRAFT":
            raise ApprovalError(f"order {order_id} is already {status}")
        txn.execute_update(
            "UPDATE PurchaseOrders SET Status = @status, DecidedAt = PENDING_COMMIT_TIMESTAMP() "
            "WHERE OrderId = @order_id AND Status = 'DRAFT'",
            params={"status": decision, "order_id": order_id},
            param_types={"status": spanner.param_types.STRING, "order_id": spanner.param_types.STRING},
        )
        txn.insert(
            "ApprovalLog",
            columns=("OrderId", "DecidedAt", "DecidedBy", "Decision", "Reason", "EvidenceHash"),
            values=[(order_id, spanner.COMMIT_TIMESTAMP, planner_id, decision, reason[:500], digest)],
        )

    db.run_in_transaction(work)
    return DecisionResult(order_id=order_id, status=decision, evidence_hash=digest)


def approval_log(db: Any, order_id: str) -> list[dict[str, Any]]:
    from google.cloud import spanner

    with db.snapshot() as snap:
        result = snap.execute_sql(
            "SELECT OrderId, DecidedBy, Decision, Reason, EvidenceHash FROM ApprovalLog "
            "WHERE OrderId = @order_id ORDER BY DecidedAt",
            params={"order_id": order_id},
            param_types={"order_id": spanner.param_types.STRING},
        )
        keys = ("order_id", "decided_by", "decision", "reason", "evidence_hash")
        return [dict(zip(keys, row, strict=True)) for row in result]
