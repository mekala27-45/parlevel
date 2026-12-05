import re

import pytest

np = pytest.importorskip("numpy")
pd = pytest.importorskip("pandas")
pytest.importorskip("sklearn")

from parlevel.data import bq  # noqa: E402
from parlevel.model import core  # noqa: E402


def _frame(items: int = 6, weeks: int = 140) -> pd.DataFrame:
    rng = np.random.default_rng(0)
    rows = []
    start = pd.Timestamp("2023-01-02")
    for i in range(items):
        series = 50 + 20 * i + 10 * np.sin(np.arange(weeks) / 8) + rng.normal(0, 3, weeks)
        for t in range(weeks):

            def lag(k: int) -> float | None:
                return float(series[t - k]) if t - k >= 0 else None

            prev = series[max(0, t - 4) : t]
            rows.append(
                {
                    "item_number": str(1000 + i),
                    "week_start": start + pd.Timedelta(weeks=t),
                    "target_cases": float(series[t]),
                    "lag_1": lag(1),
                    "lag_2": lag(2),
                    "lag_4": lag(4),
                    "lag_8": lag(8),
                    "lag_52": lag(52),
                    "mean_4": float(prev.mean()) if len(prev) else None,
                    "mean_8": float(series[max(0, t - 8) : t].mean()) if t else None,
                    "std_8": float(series[max(0, t - 8) : t].std()) if t > 1 else None,
                    "trend": 0.1,
                    "unit_cost": 9.5,
                    "weeks_since_order": 1,
                    "new_item": t < 12,
                    "pack": 12,
                    "category": "VODKA" if i % 2 else "RUM",
                    "vendor_code": f"Vendor {i:03d}",
                    "is_holiday_week": t % 52 == 47,
                }
            )
    return pd.DataFrame(rows)


def test_feature_windows_end_one_week_before_the_target() -> None:
    sql = bq.load_all()["f01_features"].statement
    frames = re.findall(r"ROWS BETWEEN [^)]+", sql)
    assert frames
    for frame in frames:
        end = re.search(r"AND (\d+) PRECEDING\s*$", frame.strip())
        assert end and int(end.group(1)) >= 1, f"window can see the target week: {frame}"
    assert "CURRENT ROW" not in sql and "FOLLOWING" not in sql
    for lag in re.findall(r"LAG\(s\.cases, (\d+)\)", sql):
        assert int(lag) >= 1
    assert "LEAD(" not in sql


def test_splits_are_in_time_order_and_the_test_year_comes_last() -> None:
    s = core.time_splits(_frame())
    assert s.train["week_start"].max() < s.validation["week_start"].min()
    assert s.validation["week_start"].max() < s.test["week_start"].min()
    assert s.test["week_start"].nunique() == 52


def test_candidates_fit_and_report_wape_against_baselines() -> None:
    out = core.fit_and_evaluate(core.time_splits(_frame()), {"gbm": {"max_iter": 50}})
    res = out["results"]
    assert {"ridge", "gbm", "baselines", "best"} <= set(res)
    assert 0 <= res["ridge"]["wape"] < 1 and "by_volume_band" in res["gbm"]
    assert res[res["best"]]["wape"] < 0.5


def test_preprocessing_handles_missing_values_and_unseen_categories() -> None:
    s = core.time_splits(_frame())
    model = core.fit_and_evaluate(s, {"gbm": {"max_iter": 20}})["models"]["ridge"]
    row = core.prepare(s.test.head(1).copy())
    row.loc[:, "lag_52"] = np.nan
    row.loc[:, "category"] = "NEVER SEEN"
    row.loc[:, "vendor_code"] = "Vendor 999"
    assert np.isfinite(model.predict(row[core.FEATURES])).all()


def test_gate_needs_the_margin_over_last_year_and_no_regression() -> None:
    assert core.gate(0.30, 0.40, None)["promote"]
    assert not core.gate(0.39, 0.40, None)["promote"]
    assert not core.gate(0.30, 0.40, 0.28)["promote"]
