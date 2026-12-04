"""Approve or reject the drafts waiting from the last morning review run.

  python scripts/approve.py APPROVED "cover below lead time"
  python scripts/approve.py REJECTED "vendor delivery is late this week"

Reads evidence/runs/pending-approval.json written by scripts/ask.py --morning-review, resumes the
same session with the planner's decision, then reads the approval log back from Spanner.
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
import time
from pathlib import Path
from typing import Any

from parlevel import evidence
from scripts.ask import ROOT, run, runtime_resource


def main() -> None:
    decision, reason = sys.argv[1].upper(), " ".join(sys.argv[2:]) or "no reason given"
    pending = json.loads((ROOT / "evidence" / "runs" / "pending-approval.json").read_text(encoding="utf-8"))
    message: dict[str, Any] = {
        "role": "user",
        "parts": [
            {
                "function_response": {
                    "id": pending["pause"]["id"],
                    "name": "adk_request_input",
                    "response": {"result": json.dumps({"decision": decision, "reason": reason})},
                }
            }
        ],
    }
    out = asyncio.run(
        run(f"decision {decision}", pending["planner"], session_id=pending["session_id"], message=message)
    )
    for m in out["messages"]:
        print(m)
    from parlevel import orders
    from parlevel.data import spanner_db

    db = spanner_db.database()
    log = [
        row for d in (out["state"].get("decisions") or []) for row in orders.approval_log(db, d["order_id"])
    ]
    print(json.dumps(log, indent=2))
    evidence.record(
        "approval_flow",
        status="ran_on_gcp",
        raw_name=f"runtime-approval-{int(time.time())}.json",
        raw_payload={"paused_run": pending, "resumed_run": out, "approval_log": log},
        numbers={
            "drafts": len(pending["state"].get("drafts") or []),
            "decision": decision,
            "log_rows": len(log),
        },
        resources=[runtime_resource()],
        workflow_run=os.environ.get("PARLEVEL_WORKFLOW_RUN"),
    )
    Path(ROOT / "evidence" / "runs" / "pending-approval.json").unlink()


if __name__ == "__main__":
    main()
