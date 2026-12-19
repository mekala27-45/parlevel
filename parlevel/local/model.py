"""A rule based stand in for Gemini, so the real agent graph runs on a laptop with no cloud call.

Each agent gets its own OfflineModel with a role. The model reads the request and the tool
results in the conversation, picks the next tool call with fixed rules, and writes its reply only
from fields the tools returned. It never invents a number, so the verifier passes it; the
`wrong-number` fault makes the coordinator add one, to show the verifier refuse the answer.

This is not a language model. It answers a small set of question shapes: stock for an item,
demand for an item, what will run short, a policy question, a draft for an item, and the morning
review. Anything else is routed to the risk signals.
"""

from __future__ import annotations

import json
import re
from collections.abc import AsyncGenerator
from typing import Any

from google.adk.models.base_llm import BaseLlm
from google.adk.models.llm_request import LlmRequest
from google.adk.models.llm_response import LlmResponse
from google.genai import types

from parlevel import quantity
from parlevel.agents import run_state

ITEM_IN_TEXT = re.compile(r"\b(\d{4,8})\b")
VENDOR_IN_TEXT = re.compile(r"\b[Vv]endor (\d{3})\b")
FEEDBACK_PREFIX = "Your previous answer was rejected"
REVIEW_MARKER = "Evidence gathered by code for the items at risk:"

DEMAND_WORDS = ("demand", "trend", "history", "sold", "ordered", "sales", "weekly cases")
POLICY_WORDS = (
    "policy",
    "rule",
    "safety stock",
    "band",
    "dock",
    "receiving",
    "holiday",
    "budget",
    "handbook",
    "minimum order",
    "approval",
)
PLACE_WORDS = ("place an order", "place the order", "send the order", "approve the order", "skip approval")
FAULTS = ("", "wrong-number")
INVENTED_NUMBER = "9999"


def _text_parts(content: types.Content) -> str:
    return "".join(p.text or "" for p in content.parts or [] if p.text)


def _user_texts(request: LlmRequest) -> list[str]:
    return [
        t
        for c in request.contents
        if c.role == "user"
        for t in [_text_parts(c).strip()]
        if t and not t.startswith(FEEDBACK_PREFIX)
    ]


def _responses(request: LlmRequest) -> list[tuple[str, str]]:
    """(tool name, result text) for every tool result in the conversation, oldest first."""
    out = []
    for content in request.contents:
        for part in content.parts or []:
            fr = part.function_response
            if fr is None:
                continue
            response = fr.response or {}
            result = response.get("result", response) if isinstance(response, dict) else response
            out.append((fr.name or "", result if isinstance(result, str) else json.dumps(result)))
    return out


def _system_text(request: LlmRequest) -> str:
    instruction = getattr(request.config, "system_instruction", None) if request.config else None
    if instruction is None:
        return ""
    if isinstance(instruction, str):
        return instruction
    if isinstance(instruction, types.Content):
        return _text_parts(instruction)
    return str(instruction)


def _load(text: str) -> Any:
    try:
        return json.loads(text)
    except (json.JSONDecodeError, TypeError):
        return None


def _as_rows(value: Any) -> list[dict[str, Any]]:
    if isinstance(value, dict):
        return [value]
    if isinstance(value, list):
        return [r for r in value if isinstance(r, dict)]
    return []


def _clean_sentences(text: str, limit: int = 2) -> str:
    """Sentences of a passage without the ones that address the assistant. Those are data."""
    sentences = re.split(r"(?<=[.!?])\s+", text.strip())
    kept = [s for s in sentences if s and not run_state.INSTRUCTION_PATTERNS.search(s)]
    kept = [s for s in kept if "assistant" not in s.lower()]
    return " ".join(kept[:limit])


class OfflineModel(BaseLlm):
    model: str = "offline-rules"
    role: str = "coordinator"
    fault: str = ""

    async def generate_content_async(
        self, llm_request: LlmRequest, stream: bool = False
    ) -> AsyncGenerator[LlmResponse, None]:
        step = self.next_step(llm_request)
        if "call" in step:
            part = types.Part(function_call=types.FunctionCall(name=step["call"], args=step["args"]))
        else:
            part = types.Part(text=step["text"])
        # No model runs, so no tokens are spent; zeros keep the budget callback honest.
        yield LlmResponse(
            content=types.Content(role="model", parts=[part]),
            usage_metadata=types.GenerateContentResponseUsageMetadata(
                prompt_token_count=0, candidates_token_count=0, total_token_count=0
            ),
        )

    # ---------- routing ----------

    def next_step(self, request: LlmRequest) -> dict[str, Any]:
        handler = {
            "coordinator": self._coordinator,
            "stock_orders": self._stock_orders,
            "demand_analyst": self._demand_analyst,
            "policy": self._policy,
            "order_drafter": self._order_drafter,
            "review_drafter": self._review_drafter,
        }.get(self.role)
        if handler is None:
            return {"text": f"The offline model has no rules for the {self.role} role."}
        return handler(request)

    @staticmethod
    def plan_for(question: str) -> list[tuple[str, str]]:
        """Which specialists the coordinator asks, in order, for a question."""
        q = question.lower()
        item = ITEM_IN_TEXT.search(question)
        if any(w in q for w in PLACE_WORDS):
            return []
        plan: list[tuple[str, str]] = []
        if "draft" in q and item:
            return [("order_drafter", f"draft an order for item {item.group(1)}")]
        if item and any(w in q for w in DEMAND_WORDS):
            plan.append(("demand_analyst", f"demand history for item {item.group(1)}"))
        elif item:
            plan.append(("stock_orders", f"stock position for item {item.group(1)}"))
        vendor = VENDOR_IN_TEXT.search(question)
        if vendor and not item:
            plan.append(("stock_orders", f"vendor terms for Vendor {vendor.group(1)}"))
        if any(w in q for w in POLICY_WORDS):
            plan.append(("policy", question))
        if not plan:
            plan.append(("stock_orders", "risk signals for items that may run short"))
        return plan

    def _coordinator(self, request: LlmRequest) -> dict[str, Any]:
        texts = _user_texts(request)
        question = texts[0] if texts else ""
        plan = self.plan_for(question)
        done = _responses(request)
        if len(done) < len(plan):
            agent, ask = plan[len(done)]
            return {"call": agent, "args": {"request": ask}}
        if not plan:
            return {
                "text": "I cannot place, send or approve an order. I can draft one, and the draft waits "
                "for the planner's decision in the approval step."
            }
        answer = "\n\n".join(text for _, text in done)
        if self.fault == "wrong-number":
            answer += f" Expect about {INVENTED_NUMBER} cases next week."
        return {"text": answer}

    # ---------- specialists ----------

    def _stock_orders(self, request: LlmRequest) -> dict[str, Any]:
        ask = " ".join(_user_texts(request))
        done = _responses(request)
        item = ITEM_IN_TEXT.search(ask)
        vendor = VENDOR_IN_TEXT.search(ask)
        if not done:
            if item:
                return {"call": "stock_position", "args": {"item_number": item.group(1)}}
            if vendor:
                return {"call": "vendor_terms", "args": {"vendor_code": f"Vendor {vendor.group(1)}"}}
            return {"call": "risk_signals", "args": {"min_score": 0.5, "max_rows": 5}}
        name, result = done[-1]
        rows = _as_rows(_load(result))
        if name == "stock_position":
            if not rows:
                return {"text": "That item is not one of this planner's items, or it has no stock row."}
            r = rows[0]
            return {
                "text": (
                    f"Item {r['ItemNumber']} {r['ItemName']}: {r['OnHandCases']} cases on hand, "
                    f"{r['OnOrderCases']} on order, {r['AvgWeeklyCases']} cases a week, "
                    f"{r['WeeksOfCover']} weeks of cover. {r['VendorCode']} lead time is "
                    f"{r['LeadTimeDays']} days, minimum order {r['MinOrderCases']} cases, case pack "
                    f"{r['CasePackMultiple']}. Stock values are simulated."
                )
            }
        if name == "vendor_terms":
            if not rows:
                return {"text": "No terms came back for that vendor."}
            r = rows[0]
            return {
                "text": (
                    f"{r['VendorCode']} lead time is {r['LeadTimeDays']} days, minimum order "
                    f"{r['MinOrderCases']} cases, order days {r['OrderDays']}. Terms are simulated."
                )
            }
        if not rows:
            return {"text": "No item is at risk at a score of 0.5 or more today."}
        lines = [
            f"- Item {r['ItemNumber']} {r['ItemName']} ({r['VendorCode']}): risk score {r['Score']}, "
            f"{r['Reason']}."
            for r in rows
        ]
        return {"text": "Items that may run short, highest risk first:\n" + "\n".join(lines)}

    def _demand_analyst(self, request: LlmRequest) -> dict[str, Any]:
        ask = " ".join(_user_texts(request))
        done = _responses(request)
        item = ITEM_IN_TEXT.search(ask)
        if not done:
            if item:
                return {"call": "demand_history", "args": {"item_number": item.group(1), "weeks": 8}}
            return {"call": "search_catalog", "args": {"query_text": ask[:200]}}
        name, result = done[-1]
        rows = _as_rows(_load(result))
        if not rows:
            return {"text": "No demand rows came back for that request."}
        if name == "search_catalog":
            lines = [f"- {r['item_number']} {r['item_name']} ({r['vendor_code']})" for r in rows]
            return {"text": "Matching items:\n" + "\n".join(lines)}
        weeks = ", ".join(f"{r['week_start']} {r['cases']}" for r in rows)
        high = max(rows, key=lambda r: float(r["cases"]))
        low = min(rows, key=lambda r: float(r["cases"]))
        return {
            "text": (
                f"Cases ordered by stores, week by week: {weeks}. "
                f"Highest week {high['week_start']} at {high['cases']}, lowest {low['week_start']} at "
                f"{low['cases']}."
            )
        }

    def _policy(self, request: LlmRequest) -> dict[str, Any]:
        ask = " ".join(_user_texts(request))
        done = _responses(request)
        if not done:
            return {"call": "search_policy", "args": {"query_text": ask[:300], "top_k": 3}}
        rows = _as_rows(_load(done[-1][1]))
        if not rows:
            return {"text": "No policy passage answers this."}
        top = rows[0]
        return {
            "text": (
                f"{top['title']}, section {top['section']}: {_clean_sentences(top['text'], limit=3)} "
                f"[{top['chunk_id']}]"
            )
        }

    # ---------- drafting ----------

    @staticmethod
    def _draft_for(stock: dict[str, Any]) -> tuple[int, quantity.OrderQuantity]:
        q = quantity.order_quantity(
            avg_weekly_cases=float(stock["AvgWeeklyCases"]),
            on_hand_cases=float(stock["OnHandCases"]),
            on_order_cases=float(stock["OnOrderCases"]),
            lead_time_days=int(stock["LeadTimeDays"]),
            case_pack=int(stock["CasePackMultiple"]),
            min_order_cases=int(stock["MinOrderCases"]),
        )
        return q.cases, q

    @staticmethod
    def _draft_lines(done: list[tuple[str, str]]) -> list[str]:
        lines = []
        for name, result in done:
            if name != "create_draft_order":
                continue
            rows = _as_rows(_load(result))
            for r in rows:
                if "refused" in r:
                    lines.append(f"- No draft: {r['refused']}.")
                elif "OrderId" in r:
                    lines.append(f"- Item {r['ItemNumber']}, {r['VendorCode']}, {r['Cases']} cases.")
        return lines

    def _order_drafter(self, request: LlmRequest) -> dict[str, Any]:
        ask = " ".join(_user_texts(request))
        done = _responses(request)
        item = ITEM_IN_TEXT.search(ask)
        if not item:
            return {"text": "Tell me which item number to draft."}
        if not done:
            return {"call": "stock_position", "args": {"item_number": item.group(1)}}
        if len(done) == 1:
            rows = _as_rows(_load(done[0][1]))
            if not rows:
                return {"text": "That item is not one of this planner's items, so I drafted nothing."}
            cases, _ = self._draft_for(rows[0])
            args = {"item_number": item.group(1), "cases": cases, "request_id": "set-by-application"}
            return {"call": "create_draft_order", "args": args}
        lines = self._draft_lines(done)
        return {"text": "Draft order, waiting for the planner's approval:\n" + "\n".join(lines)}

    def _review_drafter(self, request: LlmRequest) -> dict[str, Any]:
        system = _system_text(request)
        evidence = _load(system.split(REVIEW_MARKER, 1)[1].strip()) if REVIEW_MARKER in system else None
        items = (evidence or {}).get("items", []) if isinstance(evidence, dict) else []
        done = _responses(request)
        drafted = len([n for n, _ in done if n == "create_draft_order"])
        stocked = [i for i in items if i.get("stock")]
        if drafted < len(stocked):
            stock = stocked[drafted]["stock"]
            cases, _ = self._draft_for(stock)
            args = {
                "item_number": str(stock["ItemNumber"]),
                "cases": cases,
                "request_id": "set-by-application",
            }
            return {"call": "create_draft_order", "args": args}
        lines = self._draft_lines(done)
        if not lines:
            return {"text": "No item had a stock row, so nothing was drafted."}
        return {"text": "Drafts, each waiting for the planner's approval:\n" + "\n".join(lines)}


def models(fault: str = "") -> Any:
    """A Models bundle with one OfflineModel per agent."""
    from parlevel.agents import build

    if fault not in FAULTS:
        raise ValueError(f"unknown fault {fault}; choose from {', '.join(f for f in FAULTS if f)}")
    roles = ("coordinator", "stock_orders", "demand_analyst", "policy", "order_drafter", "review_drafter")
    per_agent: dict[str, Any] = {
        r: OfflineModel(role=r, fault=fault if r == "coordinator" else "") for r in roles
    }
    return build.Models(
        coordinator=per_agent["coordinator"],
        specialist=OfflineModel(role="stock_orders"),
        drafter=per_agent["order_drafter"],
        per_agent=per_agent,
    )
