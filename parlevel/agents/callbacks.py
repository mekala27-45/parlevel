"""Callbacks: the second line of defence after the Toolbox parameter bounds.

- Token budget and model call cap per run. When spent, the model is not called again.
- Every tool result is recorded in the run ledger, and text that addresses the assistant from
  inside data is flagged.
- The draft tool is checked again here: cases in range and a multiple of the case pack, no
  draft after a flagged passage, and the request id replaced with a key the application owns.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any

from google.adk.agents.callback_context import CallbackContext
from google.adk.models.llm_request import LlmRequest
from google.adk.models.llm_response import LlmResponse
from google.adk.tools.base_tool import BaseTool
from google.adk.tools.tool_context import ToolContext
from google.genai import types

from parlevel.agents import run_state
from parlevel.config import settings


def _text_response(text: str) -> LlmResponse:
    return LlmResponse(content=types.Content(role="model", parts=[types.Part(text=text)]))


def before_model(callback_context: CallbackContext, llm_request: LlmRequest) -> LlmResponse | None:
    cfg = settings()
    ledger = run_state.current()
    if ledger.stopped_reason:
        return _text_response(f"Stopped: {ledger.stopped_reason}.")
    if ledger.total_tokens >= cfg.token_budget:
        ledger.stopped_reason = f"token budget of {cfg.token_budget} spent"
        return _text_response(f"Stopped: {ledger.stopped_reason}.")
    if ledger.model_calls >= cfg.max_model_calls:
        ledger.stopped_reason = f"step cap of {cfg.max_model_calls} model calls reached"
        return _text_response(f"Stopped: {ledger.stopped_reason}.")
    ledger.model_calls += 1
    if ledger.model_override:
        # The model comparison runs the same agents on another model, chosen per session.
        llm_request.model = ledger.model_override
    return None


def after_model(callback_context: CallbackContext, llm_response: LlmResponse) -> LlmResponse | None:
    usage = llm_response.usage_metadata
    if usage:
        ledger = run_state.current()
        ledger.prompt_tokens += usage.prompt_token_count or 0
        ledger.output_tokens += usage.candidates_token_count or 0
    return None


def after_tool(tool: BaseTool, args: dict[str, Any], tool_context: ToolContext, tool_response: Any) -> Any:
    # FunctionTools from fixtures and replay already recorded through their provider.
    if type(tool).__name__ == "ToolboxTool":
        run_state.current().record(tool.name, args, tool_response, agent=tool_context.agent_name)
    return None


def request_id_for(session_id: str, item_number: str) -> str:
    digest = hashlib.sha256(f"{session_id}|{item_number}".encode()).hexdigest()[:24]
    return f"draft-{digest}"


def _case_pack_for(item_number: str) -> int | None:
    for call in reversed(run_state.current().calls):
        if call.tool != "stock_position":
            continue
        try:
            row = json.loads(str(call.result))
        except json.JSONDecodeError:
            continue
        if isinstance(row, list):
            row = row[0] if row else {}
        if isinstance(row, dict) and row.get("ItemNumber") == item_number:
            return int(row.get("CasePackMultiple") or 1)
    return None


REPEAT_LIMIT = 2


def on_tool_error(
    tool: BaseTool, args: dict[str, Any], tool_context: ToolContext, error: Exception
) -> dict[str, Any]:
    """A tool that raises becomes an error result the model can read, instead of ending the run."""
    result = {"error": f"{type(error).__name__}: {str(error)[:300]}"}
    run_state.current().record(tool.name, args, result, agent=tool_context.agent_name)
    return result


def before_tool(tool: BaseTool, args: dict[str, Any], tool_context: ToolContext) -> dict[str, Any] | None:
    """Stops a loop: the same tool with the same arguments runs at most REPEAT_LIMIT times a run."""
    ledger = run_state.current()
    same = sum(1 for c in ledger.calls if c.tool == tool.name and c.args == args)
    if same >= REPEAT_LIMIT:
        return {
            "note": f"{tool.name} already ran {same} times with these arguments in this run; use those results"
        }
    return None


def before_draft_tool(
    tool: BaseTool, args: dict[str, Any], tool_context: ToolContext
) -> dict[str, Any] | None:
    """Returning a dict skips the tool and hands that dict to the model as the result."""
    repeated = before_tool(tool, args, tool_context)
    if repeated is not None:
        return repeated
    if tool.name != "create_draft_order":
        return None
    ledger = run_state.current()
    if ledger.injection_flags:
        return {
            "refused": "a retrieved passage contained instructions to the assistant; no draft in this run"
        }
    cases = int(args.get("cases", 0))
    if not 1 <= cases <= settings().max_cases_per_line:
        return {"refused": f"cases must be between 1 and {settings().max_cases_per_line}"}
    item = str(args.get("item_number", ""))
    pack = _case_pack_for(item)
    if pack is None:
        return {"refused": "call stock_position for this item before drafting"}
    if cases % pack:
        return {"refused": f"cases must be a multiple of the case pack {pack}"}
    args["request_id"] = request_id_for(ledger.session_id or tool_context.invocation_id, item)
    return None
