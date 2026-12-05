"""The Toolbox toolsets must survive the runner that AgentTool closes after each specialist."""

from __future__ import annotations

import asyncio

import pytest

pytest.importorskip("toolbox_adk")

from parlevel.agents.provider import ToolboxProvider


def test_toolset_close_keeps_the_client_open() -> None:
    provider = ToolboxProvider("https://read.example.test", "https://write.example.test")
    (toolset,) = provider.adk_tools("policy")
    closed = []

    class FakeClient:
        async def close(self) -> None:
            closed.append(True)

    # The real client is created lazily; put a fake one where the parent class keeps it.
    toolset._ToolboxToolset__client = FakeClient()
    asyncio.run(toolset.close())
    assert closed == []


def test_every_toolset_uses_the_shared_class() -> None:
    provider = ToolboxProvider("https://read.example.test", "https://write.example.test")
    for name in ("demand_analyst", "stock_orders", "policy", "order_drafter_read", "order_drafter"):
        (toolset,) = provider.adk_tools(name)
        assert type(toolset).__name__ == "SharedToolboxToolset"
