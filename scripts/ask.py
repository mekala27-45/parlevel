"""Ask the deployed agent a question, or start the morning review, and print what happened.

python scripts/ask.py "What will run short this week?"
python scripts/ask.py --morning-review
python scripts/ask.py --record "question"   also writes an evidence file
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import time
from pathlib import Path
from typing import Any

from parlevel import evidence
from parlevel.config import settings

ROOT = Path(__file__).resolve().parent.parent
MORNING = "/morning-review"


def runtime_resource() -> str:
    if os.environ.get("PARLEVEL_RUNTIME"):
        return os.environ["PARLEVEL_RUNTIME"]
    env = (ROOT / "infra" / "runtime.env").read_text(encoding="utf-8")
    return env.strip().split("=", 1)[1]


_CLIENT: list[Any] = []


def remote_app() -> Any:
    import agentplatform

    cfg = settings()
    # Keep the client alive for the whole process: its HTTP session closes when it is collected.
    if not _CLIENT:
        _CLIENT.append(agentplatform.Client(project=cfg.project_id, location=cfg.region))
    client = _CLIENT[0]
    # The Agent Platform SDK 2.x names the collection runtimes (formerly agent_engines).
    collection = getattr(client, "runtimes", None) or client.agent_engines
    return collection.get(name=runtime_resource())


def summarize(event: dict[str, Any], out: dict[str, Any]) -> None:
    author = event.get("author", "")
    for part in (event.get("content") or {}).get("parts") or []:
        if "function_call" in part:
            call = part["function_call"]
            out["calls"].append(
                {"agent": author, "name": call.get("name"), "args": call.get("args"), "id": call.get("id")}
            )
            if call.get("name") == "adk_request_input":
                out["pause"] = {"id": call.get("id"), "args": call.get("args")}
        if "function_response" in part:
            resp = part["function_response"]
            out["responses"].append(
                {"agent": author, "name": resp.get("name"), "response": str(resp.get("response"))[:800]}
            )
        if part.get("text") and author == "parlevel":
            out["messages"].append(part["text"])


async def run(
    question: str,
    planner: str,
    session_id: str | None = None,
    message: Any = None,
    mode: str = "multi",
    model_id: str = "",
) -> dict[str, Any]:
    from parlevel.data import bq

    app = remote_app()
    state = {"planner_id": planner, "as_of": bq.as_of_date().isoformat(), "mode": mode, "model_id": model_id}
    if session_id is None:
        session = app.create_session(user_id=planner, state=state)
        session_id = session["id"] if isinstance(session, dict) else session.id
    out: dict[str, Any] = {
        "question": question,
        "planner": planner,
        "session_id": session_id,
        "calls": [],
        "responses": [],
        "messages": [],
        "pause": None,
    }
    started = time.monotonic()
    async for event in app.async_stream_query(
        user_id=planner, session_id=session_id, message=message or question
    ):
        summarize(event if isinstance(event, dict) else json.loads(json.dumps(event, default=str)), out)
    out["seconds"] = round(time.monotonic() - started, 2)
    final = app.get_session(user_id=planner, session_id=session_id)
    state_now = final["state"] if isinstance(final, dict) else final.state
    out["state"] = {
        k: state_now.get(k)
        for k in ("verdict", "final", "injection_flags", "drafts", "decisions", "usage", "tool_results")
    }
    cfg = settings()
    out["trace_link"] = f"https://console.cloud.google.com/traces/explorer?project={cfg.project_id}"
    return out


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("question", nargs="?", default="")
    parser.add_argument("--planner", default="pl-01")
    parser.add_argument("--morning-review", action="store_true")
    parser.add_argument("--record", action="store_true")
    parser.add_argument("--key", default="", help="ledger key to record under")
    args = parser.parse_args()
    question = MORNING if args.morning_review else args.question
    out = asyncio.run(run(question, args.planner))
    for c in out["calls"]:
        print(f"call  {c['agent']:>16} -> {c['name']} {json.dumps(c['args'])[:160]}")
    for m in out["messages"]:
        print(f"\n{m}\n")
    if not out["messages"]:
        for raw in out.get("raw_events", [])[:10]:
            print(f"event {raw}")
    print(f"verdict: {out['state'].get('verdict')}")
    print(f"seconds: {out['seconds']}  session: {out['session_id']}\ntrace: {out['trace_link']}")
    if out["pause"]:
        Path(ROOT / "evidence" / "runs").mkdir(parents=True, exist_ok=True)
        (ROOT / "evidence" / "runs" / "pending-approval.json").write_text(
            json.dumps(out, indent=2, default=str), "utf-8"
        )
        print("paused for approval; run scripts/approve.py")
    if args.record:
        key = args.key or ("approval_flow" if args.morning_review else "multi_agent")
        slug = "morning-review" if args.morning_review else "question"
        verdict = out["state"].get("verdict") or {}
        evidence.record(
            key,
            status="ran_on_gcp",
            raw_name=f"runtime-{slug}-{int(time.time())}.json",
            raw_payload=out,
            numbers={
                "seconds": out["seconds"],
                "tool_calls": len(out["calls"]),
                "verified": verdict.get("ok"),
                "numbers_checked": verdict.get("numbers_checked"),
            },
            resources=[runtime_resource()],
            workflow_run=os.environ.get("PARLEVEL_WORKFLOW_RUN"),
        )


if __name__ == "__main__":
    main()
