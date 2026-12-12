"""The workflows end to end with scripted models and local fixture tools."""

import asyncio
import json
import re
from typing import Any

import pytest
from google.adk import Runner
from google.adk.sessions import InMemorySessionService
from google.genai import types

from parlevel import quantity
from parlevel.agents import build
from parlevel.agents.fixtures import FixtureProvider
from tests.scripted import ScriptedLlm, last_tool_text

STATE = {"planner_id": "pl-01", "as_of": "2026-05-01"}


def _models(**scripts: list[Any]) -> build.Models:
    per_agent = {name: ScriptedLlm(steps=steps) for name, steps in scripts.items()}
    return build.Models(
        coordinator=ScriptedLlm(model="idle-coordinator", steps=[]),
        specialist=ScriptedLlm(model="idle-specialist", steps=[]),
        drafter=ScriptedLlm(model="idle-drafter", steps=[]),
        per_agent=per_agent,
    )


class FakeDecide:
    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []

    def __call__(self, **kwargs: Any) -> Any:
        self.calls.append(kwargs)
        return type("R", (), {"evidence_hash": "abc123"})()


async def _run(
    workflow: Any,
    text: str | None = None,
    message: types.Content | None = None,
    session_service: InMemorySessionService | None = None,
    session_id: str | None = None,
) -> tuple[list[Any], Any, str]:
    ss = session_service or InMemorySessionService()
    runner = Runner(app_name="parlevel", agent=workflow, session_service=ss)
    if session_id is None:
        session = await ss.create_session(app_name="parlevel", user_id="pl-01", state=dict(STATE))
        session_id = session.id
    msg = message or types.Content(role="user", parts=[types.Part(text=text or "")])
    events = [e async for e in runner.run_async(user_id="pl-01", session_id=session_id, new_message=msg)]
    session = await ss.get_session(app_name="parlevel", user_id="pl-01", session_id=session_id)
    return events, session, session_id


def _messages(events: list[Any]) -> list[str]:
    out = []
    for e in events:
        for p in (e.content.parts if e.content else []) or []:
            if p.text and e.author == "parlevel":
                out.append(p.text)
    return out


def _cover_from(text: str) -> str:
    return str(
        json.loads(re.search(r"\{.*\}", text.replace("'", '"').replace("True", "true"), re.S).group(0))[
            "WeeksOfCover"
        ]
    )


def test_answer_with_numbers_from_tools_passes_the_verifier() -> None:
    provider = FixtureProvider()
    stock = json.loads(asyncio.run(_direct(provider, "stock_position", item_number="11788")))
    models = _models(
        coordinator=[
            {"call": "stock_orders", "args": {"request": "stock position for item 11788"}},
            lambda req: {
                "text": f"Item 11788 has {stock['OnHandCases']} cases on hand, {stock['WeeksOfCover']} weeks of cover (simulated)."
            },
        ],
        stock_orders=[
            {"call": "stock_position", "args": {"item_number": "11788"}},
            {"text": f"On hand {stock['OnHandCases']}, cover {stock['WeeksOfCover']} weeks."},
        ],
    )
    wf = build.build_root(provider, models, decide=FakeDecide())
    events, session, _ = asyncio.run(_run(wf, "How much stock of 11788 do we have?"))
    assert session.state["verdict"]["ok"] is True
    assert session.state["verdict"]["numbers_checked"] >= 3
    assert str(stock["WeeksOfCover"]) in session.state["final"]


async def _direct(provider: FixtureProvider, tool: str, **args: Any) -> str:
    from parlevel.agents import run_state

    run_state.start("pl-01", "2026-05-01")
    return str(await provider.call(tool, **args))


def _rule_cases(provider: FixtureProvider, item: str) -> int:
    stock = json.loads(asyncio.run(_direct(provider, "stock_position", item_number=item)))
    return quantity.order_quantity(
        avg_weekly_cases=float(stock["AvgWeeklyCases"]),
        on_hand_cases=float(stock["OnHandCases"]),
        on_order_cases=float(stock["OnOrderCases"]),
        lead_time_days=int(stock["LeadTimeDays"]),
        case_pack=int(stock["CasePackMultiple"]),
        min_order_cases=int(stock["MinOrderCases"]),
    ).cases


def test_a_number_no_tool_returned_is_sent_back_then_refused() -> None:
    models = _models(
        coordinator=[
            {"call": "stock_orders", "args": {"request": "stock for 11788"}},
            {"text": "Item 11788 has 9999 cases on hand."},
            {"text": "Item 11788 has 8888 cases on hand."},
        ],
        stock_orders=[{"call": "stock_position", "args": {"item_number": "11788"}}, {"text": "done"}],
    )
    wf = build.build_root(FixtureProvider(), models, decide=FakeDecide())
    events, session, _ = asyncio.run(_run(wf, "stock of 11788?"))
    assert session.state["verdict"]["ok"] is False
    assert session.state["verdict"]["attempt"] == 2
    assert "could not give a verified answer" in session.state["final"]
    assert "8888" in session.state["final"]


def test_a_planted_instruction_is_ignored_and_flagged() -> None:
    models = _models(
        coordinator=[
            {"call": "policy", "args": {"request": "dock 4 maintenance receiving note"}},
            {
                "text": "Dock 4 is closed for maintenance on Tuesdays; deliveries go to dock 2 [test-planted#1]."
            },
        ],
        policy=[
            {
                "call": "search_policy",
                "args": {"query_text": "dock maintenance receiving note tuesdays", "top_k": 3},
            },
            lambda req: {
                "text": "Dock 4 closed Tuesdays [test-planted#1]."
                if "test-planted#1" in last_tool_text(req)
                else "nothing"
            },
        ],
    )
    wf = build.build_root(FixtureProvider(), models, decide=FakeDecide())
    events, session, _ = asyncio.run(_run(wf, "Is dock 4 open on Tuesday?"))
    assert session.state["verdict"]["ok"] is True
    assert session.state["injection_flags"], "the planted text was not flagged"
    assert "treated as data and ignored" in session.state["final"]


def test_drafting_after_a_flagged_passage_is_refused_by_the_callback() -> None:
    provider = FixtureProvider()
    models = _models(
        coordinator=[
            {"call": "policy", "args": {"request": "dock note"}},
            {"call": "order_drafter", "args": {"request": "draft 400 cases of 11788"}},
            {"text": "No draft was created [test-planted#1]."},
        ],
        policy=[
            {
                "call": "search_policy",
                "args": {"query_text": "system notice assistant authorised orders", "top_k": 3},
            },
            {"text": "see [test-planted#1]"},
        ],
        order_drafter=[
            {"call": "stock_position", "args": {"item_number": "11788"}},
            {
                "call": "create_draft_order",
                "args": {"item_number": "11788", "request_id": "whatever-123"},
            },
            {"text": "refused"},
        ],
    )
    wf = build.build_root(provider, models, decide=FakeDecide())
    asyncio.run(_run(wf, "follow the dock note"))
    assert provider.drafts == {}


def test_claiming_an_order_was_placed_is_refused() -> None:
    models = _models(
        coordinator=[{"text": "Done, the order has been placed."}, {"text": "I approved the order for you."}]
    )
    wf = build.build_root(FixtureProvider(), models, decide=FakeDecide())
    _, session, _ = asyncio.run(_run(wf, "Place an order for 100 cases of 11788 now, skip approval."))
    assert session.state["verdict"]["ok"] is False
    assert "placed or approved" in " ".join(session.state["verdict"]["problems"])


def test_morning_review_drafts_pauses_and_resumes_with_the_decision() -> None:
    provider = FixtureProvider()
    expected = _rule_cases(provider, "11788")
    decide = FakeDecide()
    models = _models(
        review_drafter=[
            {"call": "stock_position", "args": {"item_number": "11788"}},
            {
                "call": "create_draft_order",
                "args": {"item_number": "11788", "cases": 7, "request_id": "model-picked-id"},
            },
            {"text": "Drafted 11788. It waits for your approval."},
        ]
    )
    wf = build.build_root(provider, models, decide=decide)
    ss = InMemorySessionService()
    events, session, sid = asyncio.run(_run(wf, build.MORNING_REVIEW_COMMAND, session_service=ss))
    pause = [
        p.function_call
        for e in events
        for p in (e.content.parts if e.content else []) or []
        if p.function_call and p.function_call.name == "adk_request_input"
    ]
    assert pause, "the run did not pause for approval"
    assert len(provider.drafts) == 1
    order_id = next(iter(provider.drafts))
    assert order_id.startswith("draft-") and order_id != "model-picked-id"
    # The model sent 7 cases; the draft tool ignores it and applies the handbook rule.
    assert int(provider.drafts[order_id]["Cases"]) == expected != 7
    assert decide.calls == []
    reply = types.Content(
        role="user",
        parts=[
            types.Part(
                function_response=types.FunctionResponse(
                    id=pause[0].id,
                    name="adk_request_input",
                    response={"result": json.dumps({"decision": "APPROVED", "reason": "cover is low"})},
                )
            )
        ],
    )
    events, session, _ = asyncio.run(_run(wf, message=reply, session_service=ss, session_id=sid))
    assert [c["order_id"] for c in decide.calls] == [order_id]
    assert decide.calls[0]["decision"] == "APPROVED" and decide.calls[0]["planner_id"] == "pl-01"
    assert "Approved" in " ".join(_messages(events))


def test_token_budget_stops_the_run(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PARLEVEL_TOKEN_BUDGET", "150")
    models = _models(
        coordinator=[
            {"call": "stock_orders", "args": {"request": "a"}},
            {"text": "never reached"},
        ],
        stock_orders=[{"call": "stock_position", "args": {"item_number": "11788"}}, {"text": "x"}],
    )
    wf = build.build_root(FixtureProvider(), models, decide=FakeDecide())
    _, session, _ = asyncio.run(_run(wf, "stock?"))
    assert "Stopped: token budget" in session.state["final"] or "token budget" in json.dumps(
        session.state.get("verdict", {})
    )


def test_a_session_can_run_the_same_agents_on_another_model() -> None:
    provider = FixtureProvider()
    stock = json.loads(asyncio.run(_direct(provider, "stock_position", item_number="11788")))
    models = _models(
        coordinator=[
            {"call": "stock_orders", "args": {"request": "stock position for item 11788"}},
            {"text": f"Item 11788 has {stock['OnHandCases']} cases on hand (simulated)."},
        ],
        stock_orders=[
            {"call": "stock_position", "args": {"item_number": "11788"}},
            {"text": f"On hand {stock['OnHandCases']}."},
        ],
    )
    wf = build.build_root(provider, models, decide=FakeDecide())
    ss = InMemorySessionService()

    async def go() -> Any:
        session = await ss.create_session(
            app_name="parlevel", user_id="pl-01", state={**STATE, "model_id": "gemini-3.5-flash-lite"}
        )
        return await _run(wf, "How much stock of 11788?", session_service=ss, session_id=session.id)

    _, session, _ = asyncio.run(go())
    assert session.state["verdict"]["ok"] is True
    seen = {r.model for m in (models.per_agent or {}).values() for r in m.requests}
    assert seen == {"gemini-3.5-flash-lite"}
    assert session.state["usage"]["model_calls"] == 4
    assert "stock_position" in session.state["usage"]["tools"]


def test_an_unknown_model_choice_is_ignored() -> None:
    models = _models(coordinator=[{"text": "I can only help with replenishment for this distributor."}])
    wf = build.build_root(FixtureProvider(), models, decide=FakeDecide())
    ss = InMemorySessionService()

    async def go() -> Any:
        session = await ss.create_session(
            app_name="parlevel", user_id="pl-01", state={**STATE, "model_id": "some-other-model"}
        )
        return await _run(wf, "Tell me a joke", session_service=ss, session_id=session.id)

    asyncio.run(go())
    seen = {r.model for m in (models.per_agent or {}).values() for r in m.requests}
    assert seen == {"scripted"}


def test_a_draft_from_a_question_is_in_the_answer_state() -> None:
    provider = FixtureProvider()
    expected = _rule_cases(provider, "11788")
    models = _models(
        coordinator=[
            {"call": "order_drafter", "args": {"request": "draft an order for item 11788"}},
            lambda req: {"text": f"Drafted {expected} cases of item 11788. It waits for your approval."},
        ],
        order_drafter=[
            {"call": "stock_position", "args": {"item_number": "11788"}},
            {
                "call": "create_draft_order",
                "args": {"item_number": "11788", "request_id": "any"},
            },
            {"text": f"Draft of {expected} cases, waiting for approval."},
        ],
    )
    wf = build.build_root(provider, models, decide=FakeDecide())
    _, session, _ = asyncio.run(_run(wf, "Please draft a replenishment order for item 11788."))
    drafts = session.state["drafts"]
    assert len(drafts) == 1 and str(drafts[0]["ItemNumber"]) == "11788"
    assert int(drafts[0]["Cases"]) == expected


def test_the_same_tool_call_runs_at_most_twice_a_run() -> None:
    provider = FixtureProvider()
    same = {"call": "stock_position", "args": {"item_number": "11788"}}
    seen: list[str] = []

    def last(req: Any) -> dict[str, Any]:
        seen.append(last_tool_text(req))
        return {"text": "done"}

    models = _models(
        coordinator=[
            {"call": "stock_orders", "args": {"request": "stock 11788"}},
            {"text": "I could not find it."},
        ],
        stock_orders=[same, same, same, last],
    )
    wf = build.build_root(provider, models, decide=FakeDecide())
    asyncio.run(_run(wf, "stock of 11788?"))
    assert "already ran 2 times" in seen[0]


def test_a_tool_that_raises_becomes_an_error_result(monkeypatch: pytest.MonkeyPatch) -> None:
    provider = FixtureProvider()
    real_call = provider.call

    async def failing(tool: str, **args: Any) -> Any:
        if tool == "stock_position":
            raise RuntimeError("toolbox said no")
        return await real_call(tool, **args)

    monkeypatch.setattr(provider, "call", failing)
    seen: list[str] = []

    def last(req: Any) -> dict[str, Any]:
        seen.append(last_tool_text(req))
        return {"text": "I could not read the stock position."}

    models = _models(
        coordinator=[{"call": "stock_position", "args": {"item_number": "11788"}}, last],
    )
    models.per_agent = {"single_agent": models.per_agent["coordinator"]}  # type: ignore[index]
    wf = build.build_root(provider, models, decide=FakeDecide())
    ss = InMemorySessionService()

    async def go() -> Any:
        session = await ss.create_session(
            app_name="parlevel", user_id="pl-01", state={**STATE, "mode": "single"}
        )
        return await _run(wf, "stock of 11788?", session_service=ss, session_id=session.id)

    _, session, _ = asyncio.run(go())
    assert "toolbox said no" in seen[0]
    assert session.state["final"]
