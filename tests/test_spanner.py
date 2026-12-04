import uuid
from typing import Any

import pytest

from parlevel import orders

pytestmark = pytest.mark.emulator


def _insert_draft(db: Any, order_id: str, planner: str = "pl-01", cases: int = 24) -> None:
    from google.cloud import spanner

    def work(txn: Any) -> None:
        txn.execute_update(
            "INSERT OR IGNORE INTO PurchaseOrders (OrderId, PlannerId, VendorCode, ItemNumber, Cases, Status, CreatedAt) "
            "VALUES (@id, @planner, 'Vendor 001', '11788', @cases, 'DRAFT', PENDING_COMMIT_TIMESTAMP())",
            params={"id": order_id, "planner": planner, "cases": cases},
            param_types={
                "id": spanner.param_types.STRING,
                "planner": spanner.param_types.STRING,
                "cases": spanner.param_types.INT64,
            },
        )

    db.run_in_transaction(work)


def _count(db: Any, sql: str, **params: str) -> int:
    with db.snapshot() as snap:
        return int(list(snap.execute_sql(sql, params=params or None, param_types=None))[0][0])


def test_seed_wrote_items_positions_and_rule_signals(emulator_db: Any) -> None:
    assert _count(emulator_db, "SELECT COUNT(*) FROM Items") == 3
    assert _count(emulator_db, "SELECT COUNT(*) FROM StockPositions WHERE Simulated") == 3
    assert _count(emulator_db, "SELECT COUNT(*) FROM RiskSignals") == 3
    with emulator_db.snapshot() as snap:
        planners = {r[0]: r[1] for r in snap.execute_sql("SELECT ItemNumber, PlannerId FROM Items")}
    assert planners == {"11788": "pl-01", "36308": "pl-02", "64866": "pl-03"}


def test_retrying_a_draft_insert_never_creates_a_second_draft(emulator_db: Any) -> None:
    order_id = f"req-{uuid.uuid4().hex[:8]}"
    _insert_draft(emulator_db, order_id)
    _insert_draft(emulator_db, order_id, cases=99)
    with emulator_db.snapshot() as snap:
        rows = list(snap.execute_sql(f"SELECT Cases FROM PurchaseOrders WHERE OrderId = '{order_id}'"))
    assert rows == [[24]]


def test_approval_changes_status_and_logs_the_evidence_hash(emulator_db: Any) -> None:
    order_id = f"req-{uuid.uuid4().hex[:8]}"
    _insert_draft(emulator_db, order_id)
    shown = {"order_id": order_id, "cases": 24, "cover_weeks": 0.8}
    result = orders.decide(
        emulator_db,
        order_id=order_id,
        planner_id="pl-01",
        decision="APPROVED",
        reason="cover below lead time",
        evidence_shown=shown,
    )
    assert result.status == "APPROVED"
    log = orders.approval_log(emulator_db, order_id)
    assert len(log) == 1 and log[0]["evidence_hash"] == orders.evidence_hash(shown)
    with pytest.raises(orders.ApprovalError, match="already APPROVED"):
        orders.decide(
            emulator_db,
            order_id=order_id,
            planner_id="pl-01",
            decision="REJECTED",
            reason="changed my mind",
            evidence_shown=shown,
        )


def test_a_planner_cannot_decide_another_planners_draft(emulator_db: Any) -> None:
    order_id = f"req-{uuid.uuid4().hex[:8]}"
    _insert_draft(emulator_db, order_id, planner="pl-02")
    with pytest.raises(orders.ApprovalError, match="another planner"):
        orders.decide(
            emulator_db,
            order_id=order_id,
            planner_id="pl-01",
            decision="APPROVED",
            reason="x",
            evidence_shown={},
        )


def test_zero_cases_is_rejected_by_the_schema(emulator_db: Any) -> None:
    with pytest.raises(Exception, match="(?i)check|violat"):
        _insert_draft(emulator_db, f"req-{uuid.uuid4().hex[:8]}", cases=0)
