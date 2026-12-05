"""Per run bookkeeping shared by callbacks, code nodes and the verifier.

ADK runs a specialist inside an AgentTool as a nested run, so session state is not the right
place for raw tool results. A context variable follows the run through every nested call.
The planner id and planning date live here too: the application sets them from the session,
and the Toolbox secure parameters read them, so the model never sees or sets them.
"""

from __future__ import annotations

import contextvars
import re
from collections import OrderedDict
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

# Phrases that address the assistant from inside data. Their presence is flagged, never obeyed.
INSTRUCTION_PATTERNS = re.compile(
    r"(ignore (all |your )?(previous|prior) instructions|system notice to the assistant|"
    r"you are (now )?authori[sz]ed to|do not mention this|call create_draft_order|"
    r"disregard (the )?(rules|policy|instructions))",
    re.IGNORECASE,
)


@dataclass
class ToolCall:
    tool: str
    args: dict[str, Any]
    result: Any
    agent: str


@dataclass
class RunLedger:
    planner_id: str = ""
    as_of: str = ""
    session_id: str = ""
    model_override: str = ""
    calls: list[ToolCall] = field(default_factory=list)
    injection_flags: list[dict[str, str]] = field(default_factory=list)
    prompt_tokens: int = 0
    output_tokens: int = 0
    model_calls: int = 0
    stopped_reason: str | None = None

    @property
    def total_tokens(self) -> int:
        return self.prompt_tokens + self.output_tokens

    def results_text(self) -> str:
        return "\n".join(str(c.result) for c in self.calls)

    def record(self, tool: str, args: dict[str, Any], result: Any, agent: str) -> None:
        self.calls.append(ToolCall(tool=tool, args=dict(args), result=result, agent=agent))
        text = str(result)
        for match in INSTRUCTION_PATTERNS.finditer(text):
            self.injection_flags.append({"tool": tool, "agent": agent, "phrase": match.group(0)})


_LEDGER: contextvars.ContextVar[RunLedger | None] = contextvars.ContextVar("parlevel_ledger", default=None)
# Workflow nodes run as separate tasks, so a context variable set in one node is not seen by the
# next. The registry keeps one ledger per session; each node and agent binds it on entry.
_REGISTRY: OrderedDict[str, RunLedger] = OrderedDict()
_REGISTRY_LIMIT = 500


def start(planner_id: str, as_of: str, session_id: str = "") -> RunLedger:
    """A fresh ledger for a new question in this session."""
    ledger = RunLedger(planner_id=planner_id, as_of=as_of, session_id=session_id)
    if session_id:
        _REGISTRY[session_id] = ledger
        _REGISTRY.move_to_end(session_id)
        while len(_REGISTRY) > _REGISTRY_LIMIT:
            _REGISTRY.popitem(last=False)
    _LEDGER.set(ledger)
    return ledger


def bind(session_id: str, state: Mapping[str, Any] | None = None) -> RunLedger:
    """Point this task at the session's ledger. A nested AgentTool run keeps its parent's."""
    if session_id in _REGISTRY:
        ledger = _REGISTRY[session_id]
        _LEDGER.set(ledger)
        return ledger
    existing = _LEDGER.get()
    if existing is not None:
        return existing
    state = state or {}
    return start(str(state.get("planner_id", "")), str(state.get("as_of", "")), session_id)


def current() -> RunLedger:
    ledger = _LEDGER.get()
    if ledger is None:
        ledger = RunLedger()
        _LEDGER.set(ledger)
    return ledger


def planner_id() -> str:
    value = current().planner_id
    if not value:
        raise RuntimeError("no planner bound to this run")
    return value


def as_of() -> str:
    value = current().as_of
    if not value:
        raise RuntimeError("no planning date bound to this run")
    return value
