"""Where agents and code nodes get their tools.

ToolboxProvider talks to the two MCP Toolbox services on Cloud Run. The planner id and the
planning date are secure parameters, read from the run state at call time.
FixtureProvider (parlevel/agents/fixtures.py) serves the same tools from local data for tests,
and ReplayProvider serves results recorded from a live run, for the regression gate.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any, Protocol

from parlevel.agents import run_state

# Which Toolbox service and which secure parameters each tool set needs.
TOOLSETS: dict[str, tuple[str, tuple[str, ...]]] = {
    "demand_analyst": ("read", ("planner_id", "as_of")),
    "stock_orders": ("read", ("planner_id",)),
    "policy": ("read", ()),
    "order_drafter_read": ("read", ("planner_id",)),
    "order_drafter": ("write", ("planner_id",)),
    "single_agent": ("read", ("planner_id", "as_of")),
}
TOOL_HOME: dict[str, str] = {
    "demand_history": "demand_analyst",
    "top_movers": "demand_analyst",
    "search_catalog": "demand_analyst",
    "stock_position": "stock_orders",
    "open_orders": "stock_orders",
    "risk_signals": "stock_orders",
    "vendor_terms": "stock_orders",
    "search_policy": "policy",
    "create_draft_order": "order_drafter",
}
SECURE_GETTERS: dict[str, Callable[[], str]] = {"planner_id": run_state.planner_id, "as_of": run_state.as_of}


class ToolProvider(Protocol):
    def adk_tools(self, toolset: str) -> list[Any]: ...

    async def call(self, tool: str, **args: Any) -> Any: ...


def parse_result(raw: Any) -> Any:
    """Toolbox returns JSON text, one object or a list; null when no row matched."""
    if isinstance(raw, str):
        try:
            return json.loads(raw) if raw.strip() else None
        except json.JSONDecodeError:
            return raw
    return raw


def rows(raw: Any) -> list[dict[str, Any]]:
    parsed = parse_result(raw)
    if parsed is None:
        return []
    if isinstance(parsed, dict):
        return [parsed]
    if isinstance(parsed, list):
        return [r for r in parsed if isinstance(r, dict)]
    return []


def shared_toolset_class() -> type:
    """A ToolboxToolset that outlives one runner.

    AgentTool runs each specialist in its own runner and closes that runner when the specialist
    returns. Closing a runner closes every toolset of the agent, and ToolboxToolset.close closes
    its HTTP session but keeps the client. The agents are built once per process, so the next
    specialist call found a closed session and ran with no tools ("Session is closed" in the
    Agent Runtime logs). The session now lives as long as the process.
    """
    from toolbox_adk import ToolboxToolset

    class SharedToolboxToolset(ToolboxToolset):  # type: ignore[misc]
        async def close(self) -> None:
            return None

    return SharedToolboxToolset


class ToolboxProvider:
    def __init__(self, read_url: str, write_url: str) -> None:
        self.urls = {"read": read_url, "write": write_url}
        self._core_tools: dict[str, Any] = {}

    def adk_tools(self, toolset: str) -> list[Any]:
        from toolbox_adk import CredentialStrategy

        toolset_class = shared_toolset_class()
        service, secure = TOOLSETS[toolset]
        url = self.urls[service]
        return [
            toolset_class(
                server_url=url,
                toolset_name=toolset,
                credentials=CredentialStrategy.workload_identity(target_audience=url),
                secure_params={name: SECURE_GETTERS[name] for name in secure},
            )
        ]

    async def call(self, tool: str, **args: Any) -> Any:
        """Direct call from a code node, outside any model turn. The result is recorded."""
        from toolbox_core import ToolboxClient

        toolset = TOOL_HOME[tool]
        service, secure = TOOLSETS[toolset]
        url = self.urls[service]
        token = _identity_token(url)
        async with ToolboxClient(url, client_headers={"Authorization": f"Bearer {token}"}) as client:
            core = await client.load_tool(tool)
            for name in secure:
                if name in _param_names(core, secure=True):
                    core = core.bind_secure_param(name, SECURE_GETTERS[name]())
            result = await core(**args)
        run_state.current().record(tool, args, result, agent="code")
        return result


def _param_names(core_tool: Any, secure: bool) -> set[str]:
    params = getattr(core_tool, "_secure_params" if secure else "_params", None) or []
    names = {getattr(p, "name", None) for p in params}
    return {n for n in names if n} or {"planner_id", "as_of"}


def _identity_token(audience: str) -> str:
    from parlevel.infra.idtoken import identity_token

    return identity_token(audience)


class ReplayProvider:
    """Serves tool results recorded from a live run, keyed by tool name and arguments."""

    def __init__(self, recorded: list[dict[str, Any]], fallback: ToolProvider | None = None) -> None:
        self._by_key = {self.key(r["tool"], r["args"]): r["result"] for r in recorded}
        self.fallback = fallback

    @staticmethod
    def key(tool: str, args: dict[str, Any]) -> str:
        return f"{tool}:{json.dumps(args, sort_keys=True)}"

    def adk_tools(self, toolset: str) -> list[Any]:
        from parlevel.agents import fixtures

        return fixtures.function_tools(toolset, self)

    async def call(self, tool: str, **args: Any) -> Any:
        k = self.key(tool, args)
        if k in self._by_key:
            result = self._by_key[k]
        elif self.fallback is not None:
            return await self.fallback.call(tool, **args)
        else:
            result = json.dumps({"error": f"no recorded result for {k}"})
        run_state.current().record(tool, args, result, agent="replay")
        return result
