"""Runs the real Parlevel workflow on a laptop: the same graph, callbacks and verifier as on Agent
Runtime, with the fixture tools, the rule based model and in memory approvals in place of
Toolbox, Gemini and Spanner. No network is needed; `no_network` makes sure none is used.
"""

from __future__ import annotations

import contextlib
import json
import socket
import time
from collections.abc import Iterator
from dataclasses import asdict, dataclass, field
from typing import Any, cast

from google.adk import Runner
from google.adk.sessions import InMemorySessionService
from google.genai import types

from parlevel.agents import build, run_state
from parlevel.agents.fixtures import FixtureProvider
from parlevel.local import model
from parlevel.local.orders import LocalOrders

APP = "parlevel"
# The fixture data has no calendar; this date only fills the secure parameter.
FIXTURE_AS_OF = "2026-05-01"


class NetworkBlocked(RuntimeError):
    pass


@contextlib.contextmanager
def no_network() -> Iterator[None]:
    """Refuse every outbound connection and name lookup while the block runs."""
    original_connect = socket.socket.connect
    original_connect_ex = socket.socket.connect_ex
    original_getaddrinfo = socket.getaddrinfo

    def _guard(sock: socket.socket, address: Any) -> None:
        if sock.family == socket.AF_UNIX:
            return
        raise NetworkBlocked(f"offline run tried to connect to {address}")

    def connect(sock: socket.socket, address: Any) -> None:
        _guard(sock, address)
        original_connect(sock, address)

    def connect_ex(sock: socket.socket, address: Any) -> int:
        _guard(sock, address)
        return original_connect_ex(sock, address)

    def getaddrinfo(host: Any, *args: Any, **kwargs: Any) -> Any:
        raise NetworkBlocked(f"offline run tried to look up {host}")

    socket.socket.connect = connect  # type: ignore[method-assign, assignment]
    socket.socket.connect_ex = connect_ex  # type: ignore[method-assign, assignment]
    socket.getaddrinfo = getaddrinfo
    try:
        yield
    finally:
        socket.socket.connect = original_connect  # type: ignore[method-assign]
        socket.socket.connect_ex = original_connect_ex  # type: ignore[method-assign]
        socket.getaddrinfo = original_getaddrinfo


@dataclass
class Turn:
    asked: str
    messages: list[str] = field(default_factory=list)
    tool_calls: list[dict[str, Any]] = field(default_factory=list)
    verdict: dict[str, Any] | None = None
    injection_flags: list[dict[str, str]] = field(default_factory=list)
    drafts: list[dict[str, Any]] = field(default_factory=list)
    decisions: list[dict[str, Any]] = field(default_factory=list)
    pause: dict[str, Any] | None = None
    session_id: str = ""
    seconds: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class LocalParlevel:
    def __init__(self, planner_id: str = "pl-01", fault: str = "") -> None:
        self.planner_id = planner_id
        self.provider = FixtureProvider()
        self.orders = LocalOrders(self.provider.drafts)
        self.workflow = build.build_root(self.provider, model.models(fault), decide=self.orders, judge=None)
        self.sessions = InMemorySessionService()
        # Runner is typed for a single agent; a Workflow runs the same way, as in tests/test_agents.py.
        self.runner = Runner(app_name=APP, agent=cast(Any, self.workflow), session_service=self.sessions)

    async def _new_session(self) -> str:
        state = {"planner_id": self.planner_id, "as_of": FIXTURE_AS_OF, "mode": "multi"}
        session = await self.sessions.create_session(app_name=APP, user_id=self.planner_id, state=state)
        return str(session.id)

    async def _run(self, asked: str, message: types.Content, session_id: str) -> Turn:
        turn = Turn(asked=asked, session_id=session_id)
        started = time.monotonic()
        async for event in self.runner.run_async(
            user_id=self.planner_id, session_id=session_id, new_message=message
        ):
            for part in (event.content.parts if event.content else None) or []:
                if part.text and event.author == APP:
                    turn.messages.append(part.text)
                call = part.function_call
                if call is not None and call.name == "adk_request_input":
                    turn.pause = {"id": call.id, "args": dict(call.args or {})}
        turn.seconds = round(time.monotonic() - started, 3)
        session = await self.sessions.get_session(
            app_name=APP, user_id=self.planner_id, session_id=session_id
        )
        state = dict(session.state) if session else {}
        ledger = run_state.bind(session_id)
        turn.tool_calls = [{"agent": c.agent, "tool": c.tool, "args": c.args} for c in ledger.calls]
        turn.verdict = state.get("verdict")
        turn.injection_flags = list(state.get("injection_flags") or ledger.injection_flags)
        turn.drafts = list(state.get("drafts") or [])
        turn.decisions = list(state.get("decisions") or [])
        return turn

    async def ask(self, question: str) -> Turn:
        session_id = await self._new_session()
        message = types.Content(role="user", parts=[types.Part(text=question)])
        return await self._run(question, message, session_id)

    async def morning_review(self) -> Turn:
        session_id = await self._new_session()
        command = build.MORNING_REVIEW_COMMAND
        return await self._run(
            command, types.Content(role="user", parts=[types.Part(text=command)]), session_id
        )

    async def decide(self, paused: Turn, decision: str, reason: str) -> Turn:
        if paused.pause is None:
            raise ValueError("this turn is not waiting for a decision")
        body = json.dumps({"decision": decision, "reason": reason})
        message = types.Content(
            role="user",
            parts=[
                types.Part(
                    function_response=types.FunctionResponse(
                        id=paused.pause["id"], name="adk_request_input", response={"result": body}
                    )
                )
            ],
        )
        resumed = await self._run(f"{decision}: {reason}", message, paused.session_id)
        resumed.tool_calls = resumed.tool_calls[len(paused.tool_calls) :]
        return resumed
