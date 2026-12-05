"""Data checks the pipeline runs before it trains: schema, missing rates, drift, and leakage.

Pure functions on a pandas frame of features_weekly, so the same checks run in tests and inside
the pipeline step.
"""

from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd

from parlevel.model import core

REQUIRED = ["item_number", "week_start", core.TARGET, *core.FEATURES]
NUMERIC_FOR_DRIFT = ["lag_1", "lag_52", "mean_4", "mean_8", "unit_cost", core.TARGET]
# A feature may be missing this often before the run stops. lag_52 is missing for the first year
# of every item by design, so it has its own ceiling.
MAX_MISSING = 0.05
MAX_MISSING_BY_COLUMN = {"lag_52": 0.6, "lag_8": 0.2, "std_8": 0.2, "trend": 0.25, "weeks_since_order": 0.3}
# Population stability index above this on any checked column stops the run.
MAX_PSI = 0.25


def schema(frame: pd.DataFrame) -> dict[str, Any]:
    missing = [c for c in REQUIRED if c not in frame.columns]
    return {"ok": not missing, "missing_columns": missing, "columns": len(frame.columns)}


def missing_rates(frame: pd.DataFrame) -> dict[str, Any]:
    rates = {c: round(float(frame[c].isna().mean()), 4) for c in core.FEATURES if c in frame.columns}
    over = {c: r for c, r in rates.items() if r > MAX_MISSING_BY_COLUMN.get(c, MAX_MISSING)}
    return {"ok": not over, "over_limit": over, "rates": rates}


def stats(frame: pd.DataFrame) -> dict[str, Any]:
    """Decile edges and shares per numeric column, saved so the next run can test for drift."""
    out: dict[str, Any] = {"rows": len(frame), "columns": {}}
    for c in NUMERIC_FOR_DRIFT:
        values = pd.to_numeric(frame[c], errors="coerce").dropna().to_numpy(dtype=float)
        if not len(values):
            continue
        edges = np.unique(np.quantile(values, np.linspace(0, 1, 11)))
        out["columns"][c] = {"edges": edges.tolist(), "mean": float(values.mean())}
    return out


def drift(frame: pd.DataFrame, previous: dict[str, Any] | None) -> dict[str, Any]:
    """Population stability per column against the deciles the last run saved.

    The previous run's deciles hold a tenth of its rows each, so its shares are 0.1 per bin.
    """
    if not previous:
        return {"ok": True, "checked": False, "reason": "no previous run; this run's deciles are saved"}
    result: dict[str, float] = {}
    for c, saved in previous.get("columns", {}).items():
        if c not in frame.columns:
            continue
        current = pd.to_numeric(frame[c], errors="coerce").dropna().to_numpy(dtype=float)
        edges = np.array(saved["edges"], dtype=float)
        if len(edges) < 3 or not len(current):
            continue
        inner = edges[1:-1]
        bins = len(inner) + 1
        p = np.full(bins, 1.0 / bins)
        counts = np.bincount(np.searchsorted(inner, current, side="right"), minlength=bins)
        q = np.clip(counts / counts.sum(), 1e-6, None)
        result[c] = round(float(np.sum((q - p) * np.log(q / p))), 4)
    over = {c: v for c, v in result.items() if v > MAX_PSI}
    return {"ok": not over, "checked": True, "psi": result, "over_limit": over, "max_psi": MAX_PSI}


def leakage(frame: pd.DataFrame, as_of: str) -> dict[str, Any]:
    """Every feature must come from weeks before the target week.

    Recomputes lag_1, lag_52 and mean_4 from the target column of earlier rows of the same item
    and counts rows where the stored feature disagrees. Also checks that no target week reaches the
    planning date, so no row was built from a week that had not finished.
    """
    f = frame.sort_values(["item_number", "week_start"]).reset_index(drop=True)
    target = pd.to_numeric(f[core.TARGET], errors="coerce")
    by_item = target.groupby(f["item_number"])
    expect_lag_1 = by_item.shift(1)
    expect_lag_52 = by_item.shift(52)
    # Only rows with four earlier weeks inside the frame are compared. The pipeline reads from 2019,
    # so the first weeks of an item that started in 2018 have earlier weeks the frame does not hold.
    expect_mean_4 = by_item.transform(lambda s: s.shift(1).rolling(4, min_periods=4).mean())

    def disagree(stored: pd.Series, expected: pd.Series) -> int:
        a = pd.to_numeric(stored, errors="coerce")
        both = a.notna() & expected.notna()
        return int((~np.isclose(a[both], expected[both], rtol=1e-6, atol=1e-6)).sum())

    def same_week(stored: pd.Series) -> int:
        a = pd.to_numeric(stored, errors="coerce")
        both = a.notna() & target.notna() & (target != 0)
        return int(np.isclose(a[both], target[both]).sum())

    last_week = pd.to_datetime(f["week_start"]).max()
    planning = pd.Timestamp(as_of)
    out = {
        "rows_checked": len(f),
        "lag_1_mismatches": disagree(f["lag_1"], expect_lag_1),
        "lag_52_mismatches": disagree(f["lag_52"], expect_lag_52),
        "mean_4_mismatches": disagree(f["mean_4"], expect_mean_4),
        # How often lag_1 equals the target of the same week, against how often it equals the
        # target of the week before. A leak makes the first share large.
        "lag_1_equals_same_week_target": same_week(f["lag_1"]),
        "last_target_week": str(last_week.date()),
        "planning_date": as_of,
        "last_week_ends_before_planning_date": bool(last_week + pd.Timedelta(days=7) <= planning),
    }
    out["ok"] = (
        out["lag_1_mismatches"] == 0
        and out["lag_52_mismatches"] == 0
        and out["mean_4_mismatches"] == 0
        and out["last_week_ends_before_planning_date"]
    )
    return out
