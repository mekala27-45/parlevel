"""The streaming job on the direct runner, with a test stream and a stand in model."""

from __future__ import annotations

import json
from typing import Any

import pytest

beam = pytest.importorskip("apache_beam")

from apache_beam.ml.inference.base import ModelHandler, PredictionResult  # noqa: E402
from apache_beam.options.pipeline_options import PipelineOptions  # noqa: E402
from apache_beam.testing.test_stream import TestStream  # noqa: E402
from apache_beam.testing.util import assert_that, equal_to  # noqa: E402
from apache_beam.transforms.window import TimestampedValue  # noqa: E402

from parlevel.stream import pipeline  # noqa: E402

pytestmark = pytest.mark.stream


class HalfOfLag1(ModelHandler):  # type: ignore[misc]
    def load_model(self) -> None:
        return None

    def run_inference(self, batch: Any, model: Any, inference_args: Any = None) -> Any:
        return [PredictionResult(x, float(x["lag_1"]) / 2) for x in batch]


def _base() -> dict[str, dict[str, Any]]:
    return {"11788": {"lag_1": 999.0, "lag_2": 50.0, "item_number": "11788", "category": "VODKA"}}


def _stock() -> dict[str, tuple[float, float]]:
    return {"11788": (2.0, 0.0)}


def _event(event_id: str, day: str, cases: float, item: str = "11788") -> bytes:
    return json.dumps(
        {
            "event_id": event_id,
            "item_number": item,
            "event_date": day,
            "cases": cases,
            "store": "1",
            "published_ms": 5,
        }
    ).encode()


def _ts(day: str) -> float:
    return pipeline._day_seconds(day)


def test_duplicates_malformed_late_and_rolling_sums() -> None:
    stream = (
        TestStream()
        .add_elements([TimestampedValue(_event("a", "2026-04-20", 2), _ts("2026-04-20"))])
        .add_elements([TimestampedValue(_event("a", "2026-04-20", 2), _ts("2026-04-20"))])  # duplicate
        .add_elements([TimestampedValue(b"not json", _ts("2026-04-20"))])  # malformed
        .add_elements([TimestampedValue(_event("b", "2026-04-21", 3), _ts("2026-04-21"))])
        .add_elements([TimestampedValue(_event("c", "2026-04-26", 4), _ts("2026-04-26"))])
        .add_elements([TimestampedValue(_event("d", "2026-04-21", 1), _ts("2026-04-21"))])  # late
        .add_elements(
            [TimestampedValue(_event("e", "2026-04-26", 1, item="555"), _ts("2026-04-26"))]
        )  # no row
        .advance_watermark_to_infinity()
    )
    options = PipelineOptions(streaming=True)
    with beam.Pipeline(options=options) as p:
        out = pipeline.score_stream(p | stream, HalfOfLag1(), _base, _stock, model_version="test")
        sums = out["scored"] | "sums" >> beam.Map(
            lambda r: (r["event_id"], r["live_7d"], r["predicted_next_week"])
        )
        assert_that(sums, equal_to([("a", 2.0, 1.0), ("b", 5.0, 2.5), ("c", 9.0, 4.5)]), label="scored")
        risks = out["scored"] | "risks" >> beam.Map(lambda r: (r["event_id"], r["risk_score"]))
        # stock 2 cases; predictions 1.0, 2.5, 4.5 cases -> cover 2.0, 0.8, 0.44 weeks
        assert_that(risks, equal_to([("a", 0.5), ("b", 0.8), ("c", 0.889)]), label="risk")
        reasons = out["dead"] | "reasons" >> beam.Map(lambda r: r["reason"].split(":")[0])
        assert_that(reasons, equal_to(["malformed", "late", "no feature row for item"]), label="dead")
        dropped = out["dropped"] | "dropped ids" >> beam.Map(lambda r: r["id"])
        assert_that(dropped, equal_to(["a"]), label="dropped")
