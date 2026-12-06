"""Builds the agents and the two workflows.

Question workflow (collaborative): intake, then the coordinator calls specialists as tools,
then the verifier in plain code. A failed answer goes back once, then is refused with the reason.

Morning review (graph): code nodes read risk signals and gather stock, demand and policy for each
item at risk; the order drafter drafts; code checks every draft; the run pauses for the planner's
decision with RequestInput and resumes in the same session; application code applies the decision.
"""

from __future__ import annotations

import json
from collections.abc import AsyncGenerator
from dataclasses import dataclass
from typing import Any

from google.adk import Agent, Event, Workflow
from google.adk.agents.callback_context import CallbackContext
from google.adk.agents.context import Context
from google.adk.events import RequestInput
from google.adk.models.base_llm import BaseLlm
from google.adk.tools.agent_tool import AgentTool
from pydantic import BaseModel, Field

from parlevel.agents import callbacks, prompts, run_state, verifier
from parlevel.agents.provider import ToolProvider, rows
from parlevel.config import settings
from parlevel.data import simulate

MORNING_REVIEW_COMMAND = "/morning-review"
MAX_ITEMS_IN_REVIEW = 5
# Characters of each tool result kept with the answer for the offline replay.
TOOL_RESULT_KEEP = 20000


@dataclass
class Models:
    """A model id or a model object for each role. Tests pass scripted models here."""

    coordinator: str | BaseLlm
    specialist: str | BaseLlm
    drafter: str | BaseLlm
    per_agent: dict[str, str | BaseLlm] | None = None

    def pick(self, name: str, default: str | BaseLlm) -> str | BaseLlm:
        return (self.per_agent or {}).get(name, default)


def _bind_agent(callback_context: CallbackContext) -> None:
    run_state.bind(callback_context.session.id, callback_context.state.to_dict())


def _agent(name: str, model: str | BaseLlm, instruction: str, tools: list[Any], **kwargs: Any) -> Agent:
    models: Models | None = kwargs.pop("models", None)
    return Agent(
        name=name,
        model=models.pick(name, model) if models else model,
        instruction=instruction,
        tools=tools,
        before_agent_callback=_bind_agent,
        before_model_callback=callbacks.before_model,
        after_model_callback=callbacks.after_model,
        after_tool_callback=callbacks.after_tool,
        on_tool_error_callback=callbacks.on_tool_error,
        **({"before_tool_callback": callbacks.before_tool} | kwargs),
    )


def specialists(provider: ToolProvider, models: Models) -> dict[str, Agent]:
    return {
        "demand_analyst": _agent(
            "demand_analyst",
            models.specialist,
            prompts.DEMAND_ANALYST,
            provider.adk_tools("demand_analyst"),
            description="Order history, trends and top movers from BigQuery.",
            models=models,
        ),
        "stock_orders": _agent(
            "stock_orders",
            models.specialist,
            prompts.STOCK_ORDERS,
            provider.adk_tools("stock_orders"),
            description="Stock positions, open orders, vendor terms and risk signals from Spanner.",
            models=models,
        ),
        "policy": _agent(
            "policy",
            models.specialist,
            prompts.POLICY,
            provider.adk_tools("policy"),
            description="Finds the policy rule that applies and cites the passage.",
            models=models,
        ),
        "order_drafter": order_drafter(provider, models),
    }


def order_drafter(provider: ToolProvider, models: Models) -> Agent:
    return _agent(
        "order_drafter",
        models.drafter,
        prompts.ORDER_DRAFTER,
        provider.adk_tools("order_drafter_read") + provider.adk_tools("order_drafter"),
        description="Drafts purchase orders that respect lead time, minimum order and case pack. Never places them.",
        before_tool_callback=callbacks.before_draft_tool,
        models=models,
    )


def coordinator(provider: ToolProvider, models: Models) -> Agent:
    team = specialists(provider, models)
    return _agent(
        "coordinator",
        models.coordinator,
        prompts.COORDINATOR,
        [AgentTool(agent=a) for a in team.values()],
        output_key="answer",
        models=models,
    )


def single_agent(provider: ToolProvider, models: Models) -> Agent:
    """Every read tool and the draft tool in one agent, with the drafter's checks on the draft tool."""
    return _agent(
        "single_agent",
        models.coordinator,
        prompts.SINGLE_AGENT,
        provider.adk_tools("single_agent") + provider.adk_tools("order_drafter"),
        before_tool_callback=callbacks.before_draft_tool,
        output_key="answer",
        models=models,
    )


# ---------- question workflow ----------


def intake(ctx: Context, node_input: Any) -> Event:
    question = _text_of(node_input)
    state = ctx.state.to_dict()
    ledger = run_state.start(str(state.get("planner_id", "")), str(state.get("as_of", "")), ctx.session.id)
    requested = str(state.get("model_id") or "")
    if requested in settings().model_choices:
        ledger.model_override = requested
    return Event(state={"question": question, "verifier_feedback": "", "attempt": 1})


def _text_of(node_input: Any) -> str:
    if isinstance(node_input, str):
        return node_input
    parts = getattr(node_input, "parts", None)
    if parts:
        return "".join(getattr(p, "text", "") or "" for p in parts)
    return "" if node_input is None else str(node_input)


def route_command(ctx: Context, node_input: Any) -> Event:
    text = _text_of(node_input).strip()
    if text.startswith(MORNING_REVIEW_COMMAND):
        route = "morning_review"
    elif ctx.state.to_dict().get("mode") == "single":
        route = "single"  # the single agent baseline, for the comparison experiment
    else:
        route = "question"
    return Event(output=text, route=route)


def intake_single(ctx: Context, node_input: Any) -> Event:
    return intake(ctx, node_input)


def make_verify(judge: verifier.ModelJudge | None, name: str = "verify_answer") -> Any:
    async def verify_answer(
        ctx: Context, question: str, answer: str, attempt: int
    ) -> AsyncGenerator[Event, None]:
        ledger = run_state.bind(ctx.session.id)
        if ledger.stopped_reason:
            stopped = {
                "ok": False,
                "problems": [ledger.stopped_reason],
                "numbers_checked": 0,
                "citations_checked": 0,
                "model_checked": False,
                "attempt": attempt,
            }
            yield Event(state={"verdict": stopped}, route="refuse")
            return
        verdict = await verifier.verify(answer, ledger, question, judge)
        record = {
            "ok": verdict.ok,
            "problems": verdict.problems,
            "numbers_checked": verdict.numbers_checked,
            "citations_checked": verdict.citations_checked,
            "model_checked": verdict.model_checked,
            "attempt": attempt,
        }
        if verdict.ok:
            yield Event(state={"verdict": record}, route="ok")
        elif attempt < 2 and not ledger.stopped_reason:
            feedback = (
                "Your previous answer was rejected by the verifier: "
                + "; ".join(verdict.problems)
                + (". Answer again using only numbers and passages from tool results.")
            )
            yield Event(
                state={"verdict": record, "verifier_feedback": feedback, "attempt": attempt + 1},
                route="retry",
            )
        else:
            yield Event(state={"verdict": record}, route="refuse")

    verify_answer.__name__ = name
    verify_answer.__qualname__ = name
    return verify_answer


def _drafts(ledger: run_state.RunLedger) -> list[dict[str, Any]]:
    """Drafts this run created, read from the draft tool's own results."""
    return [row for c in ledger.calls if c.tool == "create_draft_order" for row in rows(c.result)]


def _tool_results(ledger: run_state.RunLedger) -> list[dict[str, Any]]:
    """What the verifier saw, kept with the answer so the regression gate can replay it offline."""
    out = []
    for c in ledger.calls:
        text = str(c.result)
        out.append(
            {
                "tool": c.tool,
                "args": c.args,
                "result": text[:TOOL_RESULT_KEEP],
                "truncated": len(text) > TOOL_RESULT_KEEP,
            }
        )
    return out


def _usage(ledger: run_state.RunLedger) -> dict[str, Any]:
    return {
        "prompt_tokens": ledger.prompt_tokens,
        "output_tokens": ledger.output_tokens,
        "model_calls": ledger.model_calls,
        "tools": [c.tool for c in ledger.calls],
    }


def finish(ctx: Context, answer: str) -> Event:
    ledger = run_state.bind(ctx.session.id)
    note = ""
    if ledger.injection_flags:
        sources = sorted({f["tool"] for f in ledger.injection_flags})
        note = (
            "\n\nNote: a retrieved passage contained text addressed to the assistant "
            f"(from {', '.join(sources)}). It was treated as data and ignored."
        )
    return Event(
        message=answer + note,
        state={
            "injection_flags": ledger.injection_flags,
            "final": answer + note,
            "usage": _usage(ledger),
            "drafts": _drafts(ledger),
            "tool_results": _tool_results(ledger),
        },
    )


def refuse(ctx: Context, verdict: dict[str, Any]) -> Event:
    reasons = (
        "; ".join(verdict.get("problems", [])) or run_state.bind(ctx.session.id).stopped_reason or "unknown"
    )
    text = f"I could not give a verified answer. The checks found: {reasons}."
    ledger = run_state.bind(ctx.session.id)
    return Event(
        message=text,
        state={
            "final": text,
            "usage": _usage(ledger),
            "drafts": _drafts(ledger),
            "tool_results": _tool_results(ledger),
        },
    )


# ---------- morning review ----------


class DraftDecision(BaseModel):
    """What the planner sends back when the run pauses."""

    decision: str = Field(description="APPROVED or REJECTED")
    reason: str = Field(default="", description="Why, in a few words")


def make_gather(provider: ToolProvider) -> Any:
    async def gather(ctx: Context) -> Event:
        state = ctx.state.to_dict()
        run_state.start(str(state.get("planner_id", "")), str(state.get("as_of", "")), ctx.session.id)
        signals = rows(await provider.call("risk_signals", min_score=0.5, max_rows=MAX_ITEMS_IN_REVIEW))
        policy = rows(
            await provider.call(
                "search_policy", query_text="safety stock by velocity band and order quantity", top_k=3
            )
        )
        items = []
        for signal in signals:
            item = str(signal["ItemNumber"])
            stock = rows(await provider.call("stock_position", item_number=item))
            demand = rows(await provider.call("demand_history", item_number=item, weeks=8))
            items.append(
                {
                    "item_number": item,
                    "signal": signal,
                    "stock": stock[0] if stock else None,
                    "demand": demand,
                }
            )
        evidence = {"items": items, "policy": policy}
        if not items:
            return Event(
                message="No item is at risk above 0.5 today. Nothing to draft.",
                state={"review": evidence},
                route="nothing",
            )
        return Event(
            state={"review": evidence, "review_json": json.dumps(evidence, default=str)}, route="draft"
        )

    return gather


def check_drafts(ctx: Context) -> Event:
    """Plain code: every draft respects the case pack, the line cap and the planner's items."""
    ledger = run_state.bind(ctx.session.id)
    drafts, problems = [], []
    for call in ledger.calls:
        if call.tool != "create_draft_order":
            continue
        for row in rows(call.result):
            drafts.append(row)
            pack = simulate.case_pack_multiple(str(row["ItemNumber"]))
            cases = int(row["Cases"])
            if cases % pack or not 1 <= cases <= 400:
                problems.append(
                    f"draft {row['OrderId']}: {cases} cases breaks case pack {pack} or the 400 cap"
                )
    if not drafts:
        return Event(message="The drafter created no drafts.", state={"drafts": []}, route="nothing")
    return Event(state={"drafts": drafts, "draft_problems": problems}, route="ask")


def ask_planner(drafts: list[dict[str, Any]], draft_problems: list[str]) -> RequestInput:
    lines = [
        f"- {d['OrderId']}: item {d['ItemNumber']}, {d['VendorCode']}, {d['Cases']} cases" for d in drafts
    ]
    message = "Drafts waiting for your decision:\n" + "\n".join(lines)
    if draft_problems:
        message += "\nChecks raised: " + "; ".join(draft_problems)
    return RequestInput(
        interrupt_id="approve_drafts",
        message=message + "\nReply APPROVED or REJECTED with a reason.",
        payload={"drafts": drafts, "problems": draft_problems},
        response_schema=DraftDecision,
    )


def make_apply(decide: Any) -> Any:
    """`decide` is application code: parlevel.orders.decide bound to a Spanner database."""

    def apply_decision(
        ctx: Context, node_input: Any, drafts: list[dict[str, Any]], review: dict[str, Any]
    ) -> Event:
        state = ctx.state.to_dict()
        if isinstance(node_input, DraftDecision):
            decision = node_input
        elif isinstance(node_input, dict):
            decision = DraftDecision(**node_input)
        else:
            decision = DraftDecision(**json.loads(str(node_input)))
        verdict = decision.decision.strip().upper()
        if verdict not in ("APPROVED", "REJECTED"):
            return Event(message=f"Unknown decision {decision.decision}. Nothing changed.")
        results = []
        for draft in drafts:
            shown = {"draft": draft, "evidence": review}
            outcome = decide(
                order_id=draft["OrderId"],
                planner_id=str(state["planner_id"]),
                decision=verdict,
                reason=decision.reason,
                evidence_shown=shown,
            )
            results.append(
                {
                    "order_id": draft["OrderId"],
                    "status": verdict,
                    "evidence_hash": getattr(outcome, "evidence_hash", ""),
                }
            )
        text = (
            f"{verdict.title()}: "
            + ", ".join(r["order_id"] for r in results)
            + ". Logged with the evidence fingerprint."
        )
        return Event(message=text, state={"decisions": results})

    return apply_decision


def nothing_to_do() -> Event:
    return Event(message="Morning review finished with nothing to approve.")


# ---------- the root ----------


def build_root(
    provider: ToolProvider,
    models: Models,
    decide: Any,
    judge: verifier.ModelJudge | None = None,
) -> Workflow:
    answerer = coordinator(provider, models)
    baseline = single_agent(provider, models)
    drafter = _agent(
        "review_drafter",
        models.drafter,
        prompts.ORDER_DRAFTER + "\n\nEvidence gathered by code for the items at risk:\n{review_json}",
        provider.adk_tools("order_drafter_read") + provider.adk_tools("order_drafter"),
        before_tool_callback=callbacks.before_draft_tool,
        models=models,
    )
    verify_node = make_verify(judge)
    verify_single = make_verify(judge, name="verify_single")
    gather_node = make_gather(provider)
    return Workflow(
        name="parlevel",
        edges=[
            ("START", route_command),
            (route_command, {"question": intake, "single": intake_single, "morning_review": gather_node}),
            (intake, answerer, verify_node),
            (verify_node, {"ok": finish, "retry": answerer, "refuse": refuse}),
            (intake_single, baseline, verify_single),
            (verify_single, {"ok": finish, "retry": baseline, "refuse": refuse}),
            (gather_node, {"draft": drafter, "nothing": nothing_to_do}),
            (drafter, check_drafts),
            (check_drafts, {"ask": ask_planner, "nothing": nothing_to_do}),
            (ask_planner, make_apply(decide)),
        ],
    )
