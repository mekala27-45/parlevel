"""Checkers for the practice exercises. Usage: uv run python practice/check.py NUMBER"""

from __future__ import annotations

import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent


def check_1() -> None:
    sql = (HERE / "exercises" / "ex1.sql").read_text(encoding="utf-8")
    assert "order_date >=" in sql, "add a partition filter on order_date"
    assert "OVER" in sql.upper(), "the rolling average needs a window"
    from google.cloud import bigquery

    from parlevel.config import settings

    cfg = settings()
    job = bigquery.Client(project=cfg.project_id).query(
        sql.replace("{dataset}", cfg.dataset_ref), job_config=bigquery.QueryJobConfig(dry_run=True)
    )
    assert job.total_bytes_processed <= 300 * 1024**2, f"scans {job.total_bytes_processed:,} bytes"


def check_5() -> None:
    import numpy as np
    import pandas as pd

    sys.path.insert(0, str(HERE / "exercises"))
    from ex5 import build

    rng = np.random.default_rng(0)
    frame = pd.DataFrame(
        {
            "units": np.where(rng.random(400) < 0.1, np.nan, rng.lognormal(3, 1, 400)),
            "price": np.where(rng.random(400) < 0.1, np.nan, rng.normal(10, 2, 400)),
            "region": rng.choice(["n", "s", "e", "w"], 400),
            "sku": rng.choice([f"s{i}" for i in range(150)], 400),
        }
    )
    y = rng.normal(0, 1, 400)
    out = build().fit_transform(frame, y)
    assert not np.isnan(np.asarray(out, dtype=float)).any(), "missing values got through"


if __name__ == "__main__":
    {"1": check_1, "5": check_5}[sys.argv[1]]()
    print("passed")
