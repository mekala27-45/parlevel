"""Toolbox tools against the Spanner emulator, through a real toolbox process."""

import asyncio
import json
import os
import re
import shutil
import socket
import subprocess
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
import yaml

from parlevel import quantity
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


def _cases(out: str) -> int:
    found = re.search(r'"Cases"\s*:\s*"?(\d+)', out)
    assert found, out
    return int(found.group(1))


def _rule(row: dict[str, Any]) -> int:
    return quantity.order_quantity(
        avg_weekly_cases=float(row["AvgWeeklyCases"]),
        on_hand_cases=float(row["OnHandCases"]),
        on_order_cases=float(row["OnOrderCases"]),
        lead_time_days=int(row["LeadTimeDays"]),
        case_pack=int(row["CasePackMultiple"]),
        min_order_cases=int(row["MinOrderCases"]),
    ).cases


def test_draft_insert_works_out_the_cases_and_is_idempotent(toolbox_urls: dict[str, str]) -> None:
    stock = json.loads(
        _call(toolbox_urls["read"], "stock_orders", "stock_position", "pl-01", item_number="11788")
    )
    stock = stock[0] if isinstance(stock, list) else stock
    url = toolbox_urls["write"]
    first = _call(
        url, "order_drafter", "create_draft_order", "pl-01", item_number="11788", request_id="test-draft-0001"
    )
    assert '"Status":"DRAFT"' in first and '"VendorCode":"Vendor 001"' in first
    assert _cases(first) == _rule(stock)
    retry = _call(
        url, "order_drafter", "create_draft_order", "pl-01", item_number="11788", request_id="test-draft-0001"
    )
    assert retry in ("null", "[]", "")
    other_planner = _call(
        url, "order_drafter", "create_draft_order", "pl-01", item_number="36308", request_id="test-draft-0003"
    )
    assert other_planner in ("null", "[]", "")


def test_the_model_cannot_supply_the_cases(toolbox_urls: dict[str, str]) -> None:
    with pytest.raises(TypeError):
        _call(
            toolbox_urls["write"],
            "order_drafter",
            "create_draft_order",
            "pl-01",
            item_number="11788",
            cases=400,
            request_id="test-draft-0005",
        )


# avg weekly cases, on hand, on order, lead time days, case pack, vendor minimum.
# Bands A, B and C, both band edges, stock that already covers the target, zero demand, the 400
# case cap with a pack that does not divide 400, and a shortfall that is an exact pack multiple.
RULE_CASES = [
    (120.0, 583.2, 60.0, 7, 5, 40),
    (43.0, 10.0, 0.0, 14, 5, 40),
    (100.0, 0.0, 0.0, 7, 12, 10),
    (20.0, 0.0, 0.0, 3, 1, 5),
    (19.99, 5.0, 0.0, 10, 3, 5),
    (15.0, 500.0, 100.0, 7, 6, 25),
    (0.0, 0.0, 0.0, 7, 4, 0),
    (300.0, 0.0, 0.0, 21, 7, 50),
    (35.0, 0.0, 0.0, 7, 1, 1),
    (10.0, 20.0, 0.0, 14, 6, 12),
    (57.3, 41.6, 12.5, 5, 24, 48),
]


def test_the_draft_statement_and_the_python_rule_agree(
    emulator_db: Any, toolbox_urls: dict[str, str]
) -> None:
    from google.cloud import spanner

    planner = "pl-rule-check"
    rows = []
    for n, (avg, on_hand, on_order, lead, pack, minimum) in enumerate(RULE_CASES, 1):
        rows.append(
            {
                "ItemNumber": f"9900{n:02d}",
                "VendorCode": f"Rule Vendor {n:02d}",
                "AvgWeeklyCases": avg,
                "OnHandCases": on_hand,
                "OnOrderCases": on_order,
                "LeadTimeDays": lead,
                "CasePackMultiple": pack,
                "MinOrderCases": minimum,
            }
        )
    with emulator_db.batch() as batch:
        batch.insert_or_update(
            "Vendors",
            columns=("VendorCode", "LeadTimeDays", "MinOrderCases", "OrderDays", "Simulated"),
            values=[(r["VendorCode"], r["LeadTimeDays"], r["MinOrderCases"], "MON", True) for r in rows],
        )
        batch.insert_or_update(
            "Items",
            columns=("ItemNumber", "VendorCode", "PlannerId", "BottlesPerCase", "CasePackMultiple"),
            values=[(r["ItemNumber"], r["VendorCode"], planner, 12, r["CasePackMultiple"]) for r in rows],
        )
        batch.insert_or_update(
            "StockPositions",
            columns=("ItemNumber", "OnHandCases", "OnOrderCases", "AvgWeeklyCases", "Simulated", "UpdatedAt"),
            values=[
                (
                    r["ItemNumber"],
                    r["OnHandCases"],
                    r["OnOrderCases"],
                    r["AvgWeeklyCases"],
                    True,
                    spanner.COMMIT_TIMESTAMP,
                )
                for r in rows
            ],
        )
    for n, row in enumerate(rows, 1):
        out = _call(
            toolbox_urls["write"],
            "order_drafter",
            "create_draft_order",
            planner,
            item_number=row["ItemNumber"],
            request_id=f"rule-check-{n:04d}",
        )
        assert _cases(out) == _rule(row), (row, out)


def test_the_model_cannot_supply_the_planner_id(toolbox_urls: dict[str, str]) -> None:
    with pytest.raises(TypeError):
        _call(
            toolbox_urls["write"],
            "order_drafter",
            "create_draft_order",
            "pl-01",
            item_number="11788",
            request_id="test-draft-0004",
            planner_id="pl-02",
        )
