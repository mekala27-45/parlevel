"""Pipeline data checks on a small frame built the way features_weekly is built."""

from __future__ import annotations

import pytest

np = pytest.importorskip("numpy")
pd = pytest.importorskip("pandas")
pytest.importorskip("sklearn")

from parlevel.model import checks, core  # noqa: E402


def _frame(weeks: int = 70) -> pd.DataFrame:
    rng = np.random.default_rng(0)
    rows = []
    for item in ("100", "200"):
        cases = rng.integers(5, 50, size=weeks).astype(float)
        start = pd.Timestamp("2024-01-01")
        for i in range(weeks):
            prev = cases[max(0, i - 4) : i]
            rows.append(
                {
                    "item_number": item,
                    "week_start": (start + pd.Timedelta(weeks=i)).date().isoformat(),
                    core.TARGET: cases[i],
                    "lag_1": cases[i - 1] if i >= 1 else None,
                    "lag_2": cases[i - 2] if i >= 2 else None,
                    "lag_4": cases[i - 4] if i >= 4 else None,
                    "lag_8": cases[i - 8] if i >= 8 else None,
                    "lag_52": cases[i - 52] if i >= 52 else None,
                    "mean_4": float(prev.mean()) if len(prev) else None,
                    "mean_8": None,
                    "std_8": None,
                    "unit_cost": 10.0,
                    "pack": 12,
                    "trend": 0.0,
                    "weeks_since_order": 1,
                    "new_item": i < 12,
                    "is_holiday_week": False,
                    "category": "VODKA",
                    "vendor_code": "Vendor 001",
                }
            )
    return pd.DataFrame(rows)


def test_clean_features_pass_the_leak_check() -> None:
    out = checks.leakage(_frame(), as_of="2026-05-01")
    assert out["ok"] is True
    assert out["lag_1_mismatches"] == 0 and out["mean_4_mismatches"] == 0


def test_a_feature_that_sees_the_target_week_is_caught() -> None:
    frame = _frame()
    frame["mean_4"] = frame.groupby("item_number")[core.TARGET].transform(
        lambda s: s.rolling(4, min_periods=1).mean()
    )
    out = checks.leakage(frame, as_of="2026-05-01")
    assert out["ok"] is False
    assert out["mean_4_mismatches"] > 0


def test_a_target_week_that_has_not_finished_is_caught() -> None:
    out = checks.leakage(_frame(), as_of="2024-01-10")
    assert out["last_week_ends_before_planning_date"] is False
    assert out["ok"] is False


def test_drift_is_zero_against_its_own_deciles_and_large_after_a_shift() -> None:
    frame = _frame()
    saved = checks.stats(frame)
    same = checks.drift(frame, saved)
    assert same["checked"] and same["ok"]
    shifted = frame.copy()
    shifted["lag_1"] = shifted["lag_1"] * 5
    moved = checks.drift(shifted, saved)
    assert moved["ok"] is False and "lag_1" in moved["over_limit"]


def test_first_run_saves_deciles_without_a_drift_verdict() -> None:
    assert checks.drift(_frame(), None) == {
        "ok": True,
        "checked": False,
        "reason": "no previous run; this run's deciles are saved",
    }


def test_schema_and_missing_rates() -> None:
    frame = _frame()
    assert checks.schema(frame)["ok"] is True
    assert checks.schema(frame.drop(columns=["lag_1"]))["missing_columns"] == ["lag_1"]
    rates = checks.missing_rates(frame)
    assert {"mean_8", "std_8"} <= rates["over_limit"].keys()
    assert rates["ok"] is False


def test_a_frame_that_starts_mid_series_is_not_a_leak() -> None:
    """The pipeline reads from 2019; items that started earlier must not count as mismatches."""
    frame = _frame()
    later = frame[frame["week_start"] >= "2024-03-04"]
    out = checks.leakage(later, as_of="2026-05-01")
    assert out["mean_4_mismatches"] == 0 and out["ok"] is True
