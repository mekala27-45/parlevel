"""The production root agent, built from environment settings.

Agent Runtime imports `root_agent` from here. The Toolbox URLs, model ids and Spanner names come
from environment variables that scripts/deploy_runtime.py writes at deploy time. None is a secret.
"""

from __future__ import annotations

import os
from typing import Any

from parlevel.agents import build, verifier
from parlevel.agents.provider import ToolboxProvider
from parlevel.config import settings


def _decide(**kwargs: Any) -> Any:
    from parlevel import orders
    from parlevel.data import spanner_db

    return orders.decide(spanner_db.database(), **kwargs)


def make_root(single: bool = False) -> Any:
    cfg = settings()
    provider = ToolboxProvider(
        read_url=os.environ.get("PARLEVEL_TOOLBOX_READ_URL", ""),
        write_url=os.environ.get("PARLEVEL_TOOLBOX_WRITE_URL", ""),
    )
    models = build.Models(coordinator=cfg.model_flash, specialist=cfg.model_lite, drafter=cfg.model_flash)
    judge = verifier.gemini_judge(cfg.model_lite, cfg.project_id)
    return build.build_root(provider, models, decide=_decide, judge=judge, single=single)


root_agent = make_root()
