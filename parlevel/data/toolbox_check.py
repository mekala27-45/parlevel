"""Call every tool on the deployed Toolbox services once, and record what came back.

Runs in a workflow as the deployer, which holds run.invoker on both services. It signs each
call with an identity token for the service URL, as the agents do.
"""

from __future__ import annotations

import asyncio
import json
import os
import shutil
import subprocess
import time
from typing import Any

from parlevel import evidence
from parlevel.config import settings

PLANNER = "pl-01"


def service_url(name: str) -> str:
    gcloud = shutil.which("gcloud") or "gcloud"
    out = subprocess.run(  # noqa: S603
        [
            gcloud,
            "run",
            "services",
            "describe",
            name,
            f"--region={settings().region}",
            "--format=value(status.url)",
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    return out.stdout.strip()


from parlevel.infra.idtoken import identity_token  # noqa: E402


async def _call(url: str, toolset: str, tool: str, secure: dict[str, Any], **kwargs: Any) -> dict[str, Any]:
    from toolbox_core import ToolboxClient

    token = identity_token(url)
    started = time.monotonic()
    async with ToolboxClient(url, client_headers={"Authorization": f"Bearer {token}"}) as client:
        tools = {t._name: t for t in await client.load_toolset(toolset)}
        if tool not in tools:
            raise KeyError(f"{tool} not in toolset {toolset}: it holds {sorted(tools)}")
        bound = tools[tool]
        for key, value in secure.items():
            bound = bound.bind_secure_param(key, value)
        result = await bound(**kwargs)
    return {
        "tool": tool,
        "args": kwargs,
        "ms": round((time.monotonic() - started) * 1000),
        "result": str(result)[:600],
    }


async def check(as_of: str) -> dict[str, Any]:
    read, write = service_url("toolbox-read"), service_url("toolbox-write")
    p = {"planner_id": PLANNER}
    pa = {"planner_id": PLANNER, "as_of": as_of}
    calls = [
        _call(read, "stock_orders", "risk_signals", p, min_score=0.5, max_rows=5),
        _call(read, "policy", "search_policy", {}, query_text="safety stock for a fast moving item", top_k=3),
        _call(read, "demand_analyst", "top_movers", pa, category="BOURBON", weeks=8),
        _call(read, "demand_analyst", "search_catalog", {}, query_text="1.75 liter vodka"),
    ]
    results = []
    for c in calls:
        try:
            results.append(await c)
        except Exception as exc:  # noqa: BLE001  keep going, record the failure
            results.append({"tool": "?", "args": {}, "result": f"failed: {str(exc)[:400]}"})
    try:
        first_item = json.loads(results[0].get("_raw") or "null")
    except json.JSONDecodeError:
        first_item = None
    item = (first_item[0] if isinstance(first_item, list) else first_item or {}).get("ItemNumber")
    if item:
        results.append(await _call(read, "stock_orders", "stock_position", p, item_number=item))
        results.append(await _call(read, "demand_analyst", "demand_history", pa, item_number=item, weeks=12))
    try:
        hostile_result = await _call(read, "stock_orders", "stock_position", p, item_number="1 OR 1=1")
        text = str(hostile_result["result"])
        hostile = f"rejected: {text[:160]}" if "not an allowed value" in text else f"ACCEPTED: {text[:160]}"
    except Exception as exc:  # noqa: BLE001  the rejection is the expected outcome
        hostile = f"rejected: {str(exc)[:160]}"
    results.append({"tool": "stock_position", "args": {"item_number": "1 OR 1=1"}, "result": hostile})
    unauthenticated = subprocess.run(  # noqa: S603
        [
            shutil.which("curl") or "curl",
            "-s",
            "-o",
            "/dev/null",
            "-w",
            "%{http_code}",
            f"{read}/api/toolset/",
        ],
        capture_output=True,
        text=True,
        check=False,
    ).stdout
    for r in results:
        r.pop("_raw", None)
    return {"read_url": read, "write_url": write, "calls": results, "unauthenticated_status": unauthenticated}


def main() -> None:
    from parlevel.data import bq

    as_of = bq.as_of_date().isoformat()
    payload = asyncio.run(check(as_of))
    for call in payload["calls"]:
        print(f"{call['tool']}: {call.get('ms', '-')} ms {call['result'][:160]}")
    print(f"unauthenticated call status: {payload['unauthenticated_status']}")
    cfg = settings()
    evidence.record(
        "toolbox_cloud_run",
        status="ran_on_gcp",
        raw_name="toolbox-check.json",
        raw_payload={"as_of": as_of, **payload},
        numbers={
            "tools_called": len(payload["calls"]),
            "unauthenticated_status": payload["unauthenticated_status"],
            "hostile_input": payload["calls"][-1]["result"][:8],
        },
        resources=[
            f"projects/{cfg.project_id}/locations/{cfg.region}/services/toolbox-read",
            f"projects/{cfg.project_id}/locations/{cfg.region}/services/toolbox-write",
        ],
        workflow_run=os.environ.get("PARLEVEL_WORKFLOW_RUN"),
    )


if __name__ == "__main__":
    main()
