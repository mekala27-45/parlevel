import os
import uuid
from collections.abc import Iterator
from typing import Any

import pytest

FIXTURE_ITEMS = [
    {
        "item_number": "11788",
        "item_name": "Fixture Bourbon 750ml",
        "category": "STRAIGHT BOURBON WHISKIES",
        "vendor_code": "Vendor 001",
        "pack": 12,
        "unit_cost": 9.5,
        "avg_weekly_cases": 120.0,
    },
    {
        "item_number": "36308",
        "item_name": "Fixture Vodka 1.75L",
        "category": "AMERICAN VODKAS",
        "vendor_code": "Vendor 002",
        "pack": 6,
        "unit_cost": 7.25,
        "avg_weekly_cases": 300.0,
    },
    {
        "item_number": "64866",
        "item_name": "Fixture Liqueur 750ml",
        "category": "CREAM LIQUEURS",
        "vendor_code": "Vendor 014",
        "pack": 12,
        "unit_cost": 11.0,
        "avg_weekly_cases": 15.0,
    },
]


@pytest.fixture(scope="session")
def emulator_db() -> Iterator[Any]:
    if not os.environ.get("SPANNER_EMULATOR_HOST"):
        pytest.skip("needs SPANNER_EMULATOR_HOST")
    os.environ.setdefault("PARLEVEL_PROJECT", "parlevel-test")
    os.environ.setdefault("PARLEVEL_SPANNER_INSTANCE", "test-instance")
    os.environ.setdefault("PARLEVEL_SPANNER_DATABASE", f"t{uuid.uuid4().hex[:8]}")
    from parlevel.data import spanner_db, spanner_seed

    db = spanner_db.create_emulator_database()
    spanner_seed.seed(db, FIXTURE_ITEMS)
    yield db
