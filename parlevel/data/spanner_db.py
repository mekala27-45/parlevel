"""Spanner client helpers. Works against the emulator when SPANNER_EMULATOR_HOST is set."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from parlevel.config import settings

SCHEMA_PATH = Path(__file__).resolve().parent / "spanner_schema.sql"


def ddl_statements(path: Path = SCHEMA_PATH) -> list[str]:
    text = path.read_text(encoding="utf-8")
    return [s.strip() for s in text.split(";") if s.strip()]


def database() -> Any:
    from google.cloud import spanner

    cfg = settings()
    client = spanner.Client(project=cfg.project_id)
    return client.instance(cfg.spanner_instance).database(cfg.spanner_database)


def create_emulator_database(drop_first: bool = True) -> Any:
    """Create the instance and database on the emulator. Refuses to run against a real project."""
    from google.cloud import spanner

    if not os.environ.get("SPANNER_EMULATOR_HOST"):
        raise RuntimeError("create_emulator_database only runs against the Spanner emulator")
    cfg = settings()
    client = spanner.Client(project=cfg.project_id)
    instance = client.instance(
        cfg.spanner_instance,
        configuration_name=f"projects/{cfg.project_id}/instanceConfigs/emulator-config",
        node_count=1,
    )
    if not instance.exists():
        instance.create().result(60)
    db = instance.database(cfg.spanner_database, ddl_statements=ddl_statements())
    if drop_first and db.exists():
        db.drop()
        db = instance.database(cfg.spanner_database, ddl_statements=ddl_statements())
    if not db.exists():
        db.create().result(120)
    return db
