import re
from pathlib import Path

import pytest

from parlevel.config import Settings
from parlevel.data import bq


def test_every_named_query_has_a_full_header() -> None:
    queries = bq.load_all()
    assert len(queries) >= 10
    for q in queries.values():
        assert q.purpose and q.inputs and q.partition_filter
        assert q.max_bytes >= bq.MIN_MAX_BYTES
        assert q.max_bytes <= bq.HARD_MAX_BYTES, q.name


def test_queries_on_orders_filter_the_partition_column() -> None:
    for q in bq.load_all().values():
        if "{dataset}.orders`" in q.statement and q.name != "c02_orders":
            assert "order_date >=" in q.statement, f"{q.name} reads orders without a partition filter"


def test_caller_values_are_parameters_never_formatted_in() -> None:
    for q in bq.load_all().values():
        assert "%s" not in q.statement and "{0}" not in q.statement
        leftover = set(re.findall(r"\{([a-z_]+)\}", q.statement)) - {
            "dataset",
            "private",
            "project",
            "test_dataset",
            "embedding_endpoint",
        }
        assert not leftover, f"{q.name}: unknown placeholders {leftover}"


def test_render_uses_configured_dataset() -> None:
    q = bq.load_all()["q_demand_history"]
    sql = q.render(Settings(project_id="p1", bq_dataset="d1"))
    assert "`p1.d1.orders`" in sql and "{dataset}" not in sql


def test_published_tables_never_hold_real_vendor_names() -> None:
    for q in bq.load_all().values():
        if q.name == "c01_vendor_map":
            assert "{private}.vendor_map" in q.statement
            continue
        assert "vendor_name" not in q.statement, f"{q.name} touches real vendor names"


def test_header_problems_are_rejected(tmp_path: Path) -> None:
    bad = tmp_path / "x.sql"
    bad.write_text("-- name: x\n-- purpose: p\nSELECT 1\n", "utf-8")
    with pytest.raises(ValueError, match="missing"):
        bq.parse(bad)
    two = tmp_path / "y.sql"
    header = "".join(f"-- {k}: 1\n" for k in bq.REQUIRED_KEYS if k != "name")
    two.write_text(f"-- name: y\n{header}SELECT 1; SELECT 2\n", "utf-8")
    with pytest.raises(ValueError, match="one statement"):
        bq.parse(two)
