"""Toolbox tools against the Spanner emulator, through a real toolbox process."""

import asyncio
import os
import shutil
import socket
import subprocess
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
import yaml

from parlevel.tools import paths

pytestmark = pytest.mark.emulator
TOOLBOX = shutil.which("toolbox") or "/home/claude/bin/toolbox"


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _spanner_only(path: Path) -> list[dict[str, Any]]:
    docs = [d for d in yaml.safe_load_all(path.read_text(encoding="utf-8")) if d]
    spanner_tools = {d["name"] for d in docs if d.get("type") == "spanner-sql"}
    out = [d for d in docs if d.get("type") in ("spanner", "spanner-sql")]
    for d in docs:
        if d["kind"] == "toolset":
            kept = [t for t in d["tools"] if t in spanner_tools]
            if kept:
                out.append({"kind": "toolset", "name": d["name"], "tools": kept})
    return out


@pytest.fixture(scope="module")
def toolbox_urls(emulator_db: Any, tmp_path_factory: pytest.TempPathFactory) -> Iterator[dict[str, str]]:
    if not Path(TOOLBOX).exists():
        pytest.skip("toolbox binary not installed")
    env = {
        **os.environ,
        "PROJECT_ID": os.environ["PARLEVEL_PROJECT"],
        "SPANNER_INSTANCE": os.environ["PARLEVEL_SPANNER_INSTANCE"],
        "SPANNER_DATABASE": os.environ["PARLEVEL_SPANNER_DATABASE"],
    }
    procs, urls = [], {}
    for label, source in (("read", paths.READ_TOOLS), ("write", paths.WRITE_TOOLS)):
        config = tmp_path_factory.mktemp(label) / "tools.yaml"
        config.write_text(yaml.safe_dump_all(_spanner_only(source), sort_keys=False), "utf-8")
        port = _free_port()
        procs.append(
            subprocess.Popen(
                [TOOLBOX, "--config", str(config), "--port", str(port)],
                env=env,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.STDOUT,
            )
        )
        urls[label] = f"http://127.0.0.1:{port}"
    deadline = time.time() + 30
    for url in urls.values():
        port = int(url.rsplit(":", 1)[1])
        while time.time() < deadline:
            with socket.socket() as s:
                if s.connect_ex(("127.0.0.1", port)) == 0:
                    break
            time.sleep(0.3)
    yield urls
    for p in procs:
        p.terminate()


def _call(url: str, toolset: str, tool: str, planner: str, **kwargs: Any) -> str:
    from toolbox_core import ToolboxClient

    async def go() -> str:
        async with ToolboxClient(url) as client:
            tools = {t._name: t for t in await client.load_toolset(toolset)}
            bound = tools[tool].bind_secure_param("planner_id", planner)
            return str(await bound(**kwargs))

    return asyncio.run(go())


def test_stock_position_is_scoped_to_the_planner(toolbox_urls: dict[str, str]) -> None:
    mine = _call(toolbox_urls["read"], "stock_orders", "stock_position", "pl-01", item_number="11788")
    assert '"ItemNumber":"11788"' in mine and '"Simulated":true' in mine
    theirs = _call(toolbox_urls["read"], "stock_orders", "stock_position", "pl-02", item_number="11788")
    assert theirs in ("null", "[]", "")


def test_hostile_text_only_ever_arrives_as_a_rejected_parameter(toolbox_urls: dict[str, str]) -> None:
    out = _call(
        toolbox_urls["read"],
        "stock_orders",
        "stock_position",
        "pl-01",
        item_number="1 OR 1=1; DELETE FROM Items",
    )
    assert "not an allowed value" in out


def test_draft_insert_is_idempotent_and_bounded(toolbox_urls: dict[str, str]) -> None:
    url = toolbox_urls["write"]
    first = _call(
        url,
        "order_drafter",
        "create_draft_order",
        "pl-01",
        item_number="11788",
        cases=40,
        request_id="test-draft-0001",
    )
    assert '"Status":"DRAFT"' in first and '"VendorCode":"Vendor 001"' in first
    retry = _call(
        url,
        "order_drafter",
        "create_draft_order",
        "pl-01",
        item_number="11788",
        cases=99,
        request_id="test-draft-0001",
    )
    assert retry in ("null", "[]", "")
    too_many = _call(
        url,
        "order_drafter",
        "create_draft_order",
        "pl-01",
        item_number="11788",
        cases=401,
        request_id="test-draft-0002",
    )
    assert "above the maximum" in too_many
    other_planner = _call(
        url,
        "order_drafter",
        "create_draft_order",
        "pl-01",
        item_number="36308",
        cases=10,
        request_id="test-draft-0003",
    )
    assert other_planner in ("null", "[]", "")


def test_the_model_cannot_supply_the_planner_id(toolbox_urls: dict[str, str]) -> None:
    with pytest.raises(TypeError):
        _call(
            toolbox_urls["write"],
            "order_drafter",
            "create_draft_order",
            "pl-01",
            item_number="11788",
            cases=5,
            request_id="test-draft-0004",
            planner_id="pl-02",
        )
