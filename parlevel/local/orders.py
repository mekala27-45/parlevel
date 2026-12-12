"""Approvals kept in memory, with the same checks as parlevel/orders.py makes in Spanner.

A decision fails when the order is missing, belongs to another planner, or is no longer a draft.
Each decision changes the order status and writes one log row with the evidence fingerprint.
"""

from __future__ import annotations

import datetime as dt
from typing import Any

from parlevel.orders import ApprovalError, Decision, DecisionResult, evidence_hash


class LocalOrders:
    """Wraps the fixture provider's drafts, so the drafts the agents made are the ones approved."""

    def __init__(self, drafts: dict[str, dict[str, Any]]) -> None:
        self.drafts = drafts
        self.log: list[dict[str, Any]] = []

    def __call__(
        self,
        *,
        order_id: str,
        planner_id: str,
        decision: str,
        reason: str,
        evidence_shown: dict[str, Any],
    ) -> DecisionResult:
        if decision not in ("APPROVED", "REJECTED"):
            raise ApprovalError(f"unknown decision {decision}")
        order = self.drafts.get(order_id)
        if order is None:
            raise ApprovalError(f"order {order_id} does not exist")
        if order.get("PlannerId") != planner_id:
            raise ApprovalError(f"order {order_id} belongs to another planner")
        if order.get("Status") != "DRAFT":
            raise ApprovalError(f"order {order_id} is already {order.get('Status')}")
        status: Decision = "APPROVED" if decision == "APPROVED" else "REJECTED"
        digest = evidence_hash(evidence_shown)
        order["Status"] = status
        self.log.append(
            {
                "OrderId": order_id,
                "DecidedAt": dt.datetime.now(dt.UTC).isoformat(timespec="seconds"),
                "DecidedBy": planner_id,
                "Decision": status,
                "Reason": reason[:500],
                "EvidenceHash": digest,
            }
        )
        return DecisionResult(order_id=order_id, status=status, evidence_hash=digest)
