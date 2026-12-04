"""Demand model: splits, preprocessing, baselines, candidates, metrics and the promotion gate.

Pure functions on pandas frames, so the same code runs in tests, in the managed training job and
in the pipeline. One preprocessing object lives inside the saved model, so training and serving
transform rows the same way.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np
import pandas as pd
from sklearn.compose import ColumnTransformer, TransformedTargetRegressor
from sklearn.ensemble import HistGradientBoostingRegressor
from sklearn.impute import SimpleImputer
from sklearn.linear_model import Ridge
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import FunctionTransformer, OneHotEncoder, StandardScaler, TargetEncoder

SKEWED = ["lag_1", "lag_2", "lag_4", "lag_8", "lag_52", "mean_4", "mean_8", "std_8", "unit_cost", "pack"]
PLAIN = ["trend", "weeks_since_order"]
FLAGS = ["new_item", "is_holiday_week"]
SMALL_CATEGORIES = ["category"]
LARGE_CATEGORIES = ["vendor_code", "item_number"]
FEATURES = SKEWED + PLAIN + FLAGS + SMALL_CATEGORIES + LARGE_CATEGORIES
TARGET = "target_cases"


@dataclass(frozen=True)
class Splits:
    train: pd.DataFrame
    validation: pd.DataFrame
    test: pd.DataFrame


def time_splits(frame: pd.DataFrame, validation_weeks: int = 26, test_weeks: int = 52) -> Splits:
    """Train, then a validation window, then the most recent year as the test window."""
    weeks = np.sort(frame["week_start"].unique())
    test_start = weeks[-test_weeks]
    validation_start = weeks[-(test_weeks + validation_weeks)]
    usable = frame.dropna(subset=["lag_52"])
    return Splits(
        train=usable[usable["week_start"] < validation_start],
        validation=usable[(usable["week_start"] >= validation_start) & (usable["week_start"] < test_start)],
        test=usable[usable["week_start"] >= test_start],
    )


def _signed_log1p(x: Any) -> Any:
    return np.sign(x) * np.log1p(np.abs(x))


def preprocessing() -> ColumnTransformer:
    skewed = Pipeline(
        [
            ("impute", SimpleImputer(strategy="median", add_indicator=True)),
            ("log", FunctionTransformer(_signed_log1p, feature_names_out="one-to-one")),
            ("scale", StandardScaler()),
        ]
    )
    plain = Pipeline(
        [("impute", SimpleImputer(strategy="median", add_indicator=True)), ("scale", StandardScaler())]
    )
    flags = SimpleImputer(strategy="constant", fill_value=0)
    small = Pipeline(
        [
            ("impute", SimpleImputer(strategy="constant", fill_value="missing")),
            (
                "onehot",
                OneHotEncoder(handle_unknown="infrequent_if_exist", min_frequency=20, sparse_output=False),
            ),
        ]
    )
    large = Pipeline(
        [
            ("impute", SimpleImputer(strategy="constant", fill_value="missing")),
            ("target", TargetEncoder(target_type="continuous", random_state=0)),
        ]
    )
    return ColumnTransformer(
        [
            ("skewed", skewed, SKEWED),
            ("plain", plain, PLAIN),
            ("flags", flags, FLAGS),
            ("small", small, SMALL_CATEGORIES),
            ("large", large, LARGE_CATEGORIES),
        ]
    )


def candidate(name: str, params: dict[str, Any] | None = None) -> TransformedTargetRegressor:
    params = params or {}
    if name == "ridge":
        model: Any = Ridge(alpha=float(params.get("alpha", 1.0)))
    elif name == "gbm":
        model = HistGradientBoostingRegressor(
            learning_rate=float(params.get("learning_rate", 0.05)),
            max_leaf_nodes=int(params.get("max_leaf_nodes", 31)),
            min_samples_leaf=int(params.get("min_samples_leaf", 40)),
            max_iter=int(params.get("max_iter", 400)),
            l2_regularization=float(params.get("l2_regularization", 0.0)),
            random_state=0,
        )
    else:
        raise ValueError(f"unknown candidate {name}")
    pipe = Pipeline([("prep", preprocessing()), ("model", model)])
    # Demand is skewed and never negative: fit on log1p cases, predict back in cases.
    return TransformedTargetRegressor(regressor=pipe, func=np.log1p, inverse_func=np.expm1)


def prepare(frame: pd.DataFrame) -> pd.DataFrame:
    out = frame.copy()
    for col in FLAGS:
        out[col] = out[col].astype("float").fillna(0.0)
    for col in SMALL_CATEGORIES + LARGE_CATEGORIES:
        out[col] = out[col].astype("string").fillna("missing").astype(object)
    for col in SKEWED + PLAIN:
        out[col] = pd.to_numeric(out[col], errors="coerce")
    return out


def wape(actual: np.ndarray, predicted: np.ndarray) -> float:
    total = float(np.abs(actual).sum())
    return float(np.abs(actual - predicted).sum() / total) if total else 0.0


def bias(actual: np.ndarray, predicted: np.ndarray) -> float:
    total = float(np.abs(actual).sum())
    return float((predicted - actual).sum() / total) if total else 0.0


def baselines(frame: pd.DataFrame) -> dict[str, np.ndarray]:
    return {
        "same_week_last_year": frame["lag_52"].fillna(0).to_numpy(dtype=float),
        "moving_average_4": frame["mean_4"].fillna(0).to_numpy(dtype=float),
    }


def report(frame: pd.DataFrame, predicted: np.ndarray) -> dict[str, Any]:
    actual = frame[TARGET].to_numpy(dtype=float)
    volume = frame.groupby("item_number")[TARGET].transform("mean").to_numpy()
    cuts = np.quantile(volume, [0.5, 0.9]) if len(volume) else [0, 0]
    bands = {
        "low": volume <= cuts[0],
        "mid": (volume > cuts[0]) & (volume <= cuts[1]),
        "high": volume > cuts[1],
    }
    return {
        "wape": round(wape(actual, predicted), 4),
        "bias": round(bias(actual, predicted), 4),
        "rows": len(actual),
        "by_volume_band": {k: round(wape(actual[m], predicted[m]), 4) for k, m in bands.items() if m.any()},
    }


def gate(
    candidate_wape: float, baseline_wape: float, champion_wape: float | None, margin: float = 0.05
) -> dict[str, Any]:
    """Promote only if the candidate beats same week last year by the margin and is no worse than the champion."""
    beats_baseline = candidate_wape <= baseline_wape * (1 - margin)
    no_worse = champion_wape is None or candidate_wape <= champion_wape
    return {
        "promote": bool(beats_baseline and no_worse),
        "beats_baseline": bool(beats_baseline),
        "no_worse_than_champion": bool(no_worse),
        "candidate_wape": candidate_wape,
        "baseline_wape": baseline_wape,
        "champion_wape": champion_wape,
        "margin": margin,
    }


def fit_and_evaluate(splits: Splits, params: dict[str, dict[str, Any]] | None = None) -> dict[str, Any]:
    """Fit every candidate on train, score on validation; the test window is read once at the end."""
    params = params or {}
    train, validation = prepare(splits.train), prepare(splits.validation)
    results: dict[str, Any] = {
        "baselines": {k: report(validation, v) for k, v in baselines(validation).items()}
    }
    fitted = {}
    for name in ("ridge", "gbm"):
        model = candidate(name, params.get(name))
        model.fit(train[FEATURES], train[TARGET].clip(lower=0))
        fitted[name] = model
        results[name] = report(validation, np.clip(model.predict(validation[FEATURES]), 0, None))
    best = min(("ridge", "gbm"), key=lambda n: results[n]["wape"])
    results["best"] = best
    return {"results": results, "models": fitted}
