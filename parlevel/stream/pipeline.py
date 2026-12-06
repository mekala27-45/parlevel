"""The streaming job: Pub/Sub to Dataflow, with keyed state, timers and RunInference.

read -> parse and validate (bad messages to the dead letter table with the reason)
     -> drop duplicates with keyed state on the event id
     -> rolling sums per item in state, with event time timers that expire old days; late events
        to the dead letter table
     -> feature row -> RunInference against the online endpoint, batched
     -> combine with stock from Spanner -> scored events to BigQuery, risk signals to Spanner

The rules live in parlevel/stream/logic.py. `score_stream` is the part between the source and
the sinks, so tests run it on the direct runner with a test stream and a stand in model.
"""

from __future__ import annotations

import json
import time
from collections.abc import Callable, Iterable
from typing import Any

import apache_beam as beam
from apache_beam.coders import BooleanCoder, PickleCoder
from apache_beam.ml.inference.base import KeyedModelHandler, ModelHandler, PredictionResult, RunInference
from apache_beam.transforms.timeutil import TimeDomain
from apache_beam.transforms.userstate import ReadModifyWriteStateSpec, TimerSpec, on_timer

from parlevel.stream import logic

DEDUP_SECONDS = 600


class Parse(beam.DoFn):  # type: ignore[misc]
    DEAD = "dead"

    def process(self, raw: bytes) -> Iterable[Any]:
        event, reason = logic.parse(raw)
        if event is None:
            yield beam.pvalue.TaggedOutput(
                self.DEAD,
                {"id": logic.message_id(raw), "reason": reason, "raw": raw[:500].decode("utf-8", "replace")},
            )
        else:
            yield event


class DropDuplicates(beam.DoFn):  # type: ignore[misc]
    """Keyed by event id. The first copy passes; later copies within DEDUP_SECONDS are dropped."""

    DUP = "duplicate"
    SEEN = ReadModifyWriteStateSpec("seen", BooleanCoder())
    CLEAR = TimerSpec("clear", TimeDomain.REAL_TIME)

    def process(
        self,
        element: tuple[str, dict[str, Any]],
        seen: Any = beam.DoFn.StateParam(SEEN),
        clear: Any = beam.DoFn.TimerParam(CLEAR),
    ) -> Iterable[Any]:
        event_id, event = element
        if seen.read():
            yield beam.pvalue.TaggedOutput(
                self.DUP, {"id": event_id, "reason": "duplicate", "raw": json.dumps(event)}
            )
            return
        seen.write(True)
        clear.set(time.time() + DEDUP_SECONDS)
        yield event

    @on_timer(CLEAR)
    def clear_seen(self, seen: Any = beam.DoFn.StateParam(SEEN)) -> None:
        seen.clear()


class RollingDays(beam.DoFn):  # type: ignore[misc]
    """Keyed by item. Keeps cases per day for the window, and the newest date seen."""

    LATE = "late"
    DAYS = ReadModifyWriteStateSpec("days", PickleCoder())
    NEWEST = ReadModifyWriteStateSpec("newest", PickleCoder())
    EXPIRE = TimerSpec("expire", TimeDomain.WATERMARK)

    def process(
        self,
        element: tuple[str, dict[str, Any]],
        timestamp: Any = beam.DoFn.TimestampParam,
        days_state: Any = beam.DoFn.StateParam(DAYS),
        newest_state: Any = beam.DoFn.StateParam(NEWEST),
        expire: Any = beam.DoFn.TimerParam(EXPIRE),
    ) -> Iterable[Any]:
        _, event = element
        newest = newest_state.read()
        if logic.is_late(event["event_date"], newest):
            yield beam.pvalue.TaggedOutput(
                self.LATE,
                {
                    "id": event["event_id"],
                    "reason": f"late: {event['event_date']} after {newest}",
                    "raw": json.dumps(event),
                },
            )
            return
        if newest is None or event["event_date"] > newest:
            newest = event["event_date"]
            newest_state.write(newest)
        days = logic.expire(
            logic.add_day(days_state.read() or {}, event["event_date"], event["cases"]), newest
        )
        days_state.write(days)
        # Clears state for an item that goes quiet: fires a window's length after this element.
        # Days outside the window are also dropped on every event, by logic.expire above.
        expire.set(float(timestamp) + logic.WINDOW_DAYS * 86400)
        yield {**event, "live_7d": logic.window_total(days, event["event_date"])}

    @on_timer(EXPIRE)
    def expire_days(
        self,
        days_state: Any = beam.DoFn.StateParam(DAYS),
        newest_state: Any = beam.DoFn.StateParam(NEWEST),
    ) -> None:
        newest = newest_state.read()
        if newest:
            days_state.write(logic.expire(days_state.read() or {}, newest))


def _day_seconds(day: str) -> float:
    import datetime as dt

    return dt.datetime.fromisoformat(day).replace(tzinfo=dt.UTC).timestamp()


class AttachFeatures(beam.DoFn):  # type: ignore[misc]
    """Builds the model input from the item's last weekly row and the live rolling sum."""

    def __init__(self, load_base: Callable[[], dict[str, dict[str, Any]]]) -> None:
        self.load_base = load_base
        self.base: dict[str, dict[str, Any]] = {}

    def setup(self) -> None:
        self.base = self.load_base()

    def process(self, event: dict[str, Any]) -> Iterable[Any]:
        base = self.base.get(event["item_number"])
        if base is None:
            yield beam.pvalue.TaggedOutput(
                "no_features",
                {"id": event["event_id"], "reason": "no feature row for item", "raw": json.dumps(event)},
            )
            return
        yield (json.dumps(event, sort_keys=True), logic.feature_row(base, event["live_7d"]))


class Score(beam.DoFn):  # type: ignore[misc]
    """Combines the prediction with stock from Spanner, read once per worker."""

    def __init__(self, load_stock: Callable[[], dict[str, tuple[float, float]]], model_version: str) -> None:
        self.load_stock = load_stock
        self.model_version = model_version
        self.stock: dict[str, tuple[float, float]] = {}

    def setup(self) -> None:
        self.stock = self.load_stock()

    def process(self, element: tuple[str, PredictionResult]) -> Iterable[Any]:
        key, result = element
        event = json.loads(key)
        inference = result.inference
        predicted = float(inference[0] if isinstance(inference, list | tuple) else inference)
        stock = self.stock.get(event["item_number"])
        score, cover = (None, None) if stock is None else logic.risk(stock[0], stock[1], predicted)
        yield {
            "event_id": event["event_id"],
            "item_number": event["item_number"],
            "event_date": event["event_date"],
            "cases": event["cases"],
            "live_7d": event["live_7d"],
            "predicted_next_week": round(predicted, 3),
            "risk_score": score,
            "cover_weeks": cover,
            "model_version": self.model_version,
            "published_ms": event["published_ms"],
            "scored_ms": int(time.time() * 1000),
        }


def score_stream(
    raw: beam.PCollection,
    model_handler: ModelHandler,
    load_base: Callable[[], dict[str, dict[str, Any]]],
    load_stock: Callable[[], dict[str, tuple[float, float]]],
    model_version: str,
) -> dict[str, beam.PCollection]:
    parsed = raw | "parse" >> beam.ParDo(Parse()).with_outputs(Parse.DEAD, main="ok")
    unique = (
        parsed.ok
        | "key by event" >> beam.Map(lambda e: (e["event_id"], e))
        | "drop duplicates" >> beam.ParDo(DropDuplicates()).with_outputs(DropDuplicates.DUP, main="new")
    )
    rolled = (
        unique.new
        | "key by item" >> beam.Map(lambda e: (e["item_number"], e))
        | "rolling days" >> beam.ParDo(RollingDays()).with_outputs(RollingDays.LATE, main="rows")
    )
    rows = rolled.rows | "features" >> beam.ParDo(AttachFeatures(load_base)).with_outputs(
        "no_features", main="ok"
    )
    scored = (
        rows.ok
        | "predict" >> RunInference(KeyedModelHandler(model_handler))
        | "score" >> beam.ParDo(Score(load_stock, model_version))
    )
    dead = (parsed[Parse.DEAD], rolled[RollingDays.LATE], rows.no_features) | "dead letters" >> beam.Flatten()
    return {"scored": scored, "dead": dead, "dropped": unique[DropDuplicates.DUP]}


# ---------- production wiring ----------


def gcs_json_loader(uri: str) -> Callable[[], dict[str, dict[str, Any]]]:
    def load() -> dict[str, dict[str, Any]]:
        from google.cloud import storage

        b, _, p = uri.removeprefix("gs://").partition("/")
        return dict(json.loads(storage.Client().bucket(b).blob(p).download_as_text()))

    return load


def spanner_stock_loader(
    project: str, instance: str, database: str
) -> Callable[[], dict[str, tuple[float, float]]]:
    def load() -> dict[str, tuple[float, float]]:
        from google.cloud import spanner

        db = spanner.Client(project=project).instance(instance).database(database)
        with db.snapshot() as snap:
            rows = snap.execute_sql("SELECT ItemNumber, OnHandCases, OnOrderCases FROM StockPositions")
            return {r[0]: (float(r[1]), float(r[2])) for r in rows}

    return load


class WriteRisk(beam.DoFn):  # type: ignore[misc]
    """Idempotent: the key is (item, event day), so a retried bundle writes the same row again."""

    def __init__(self, project: str, instance: str, database: str) -> None:
        self.project, self.instance, self.database = project, instance, database

    def setup(self) -> None:
        from google.cloud import spanner

        self.db = spanner.Client(project=self.project).instance(self.instance).database(self.database)

    def process(self, row: dict[str, Any]) -> Iterable[Any]:
        import datetime as dt

        if row["risk_score"] is None:
            return
        event_time = dt.datetime.fromisoformat(row["event_date"]).replace(tzinfo=dt.UTC)
        reason = f"stream: {row['cover_weeks']} weeks of cover at {row['predicted_next_week']} predicted cases next week"
        with self.db.batch() as batch:
            batch.insert_or_update(
                "RiskSignals",
                columns=("ItemNumber", "EventTime", "Score", "Reason", "ModelVersion"),
                values=[
                    (
                        row["item_number"],
                        event_time,
                        row["risk_score"],
                        reason[:300],
                        row["model_version"][:60],
                    )
                ],
            )
        yield row["event_id"]


SCORED_SCHEMA = (
    "event_id:STRING,item_number:STRING,event_date:DATE,cases:FLOAT,live_7d:FLOAT,predicted_next_week:FLOAT,"
    "risk_score:FLOAT,cover_weeks:FLOAT,model_version:STRING,published_ms:INTEGER,scored_ms:INTEGER"
)
LETTER_SCHEMA = "id:STRING,reason:STRING,raw:STRING,written_ms:INTEGER"


def run(argv: list[str], settings: dict[str, str]) -> Any:
    """Starts the streaming job and returns the running pipeline result."""
    from apache_beam.ml.inference.vertex_ai_inference import VertexAIModelHandlerJSON
    from apache_beam.options.pipeline_options import PipelineOptions

    s = settings
    options = PipelineOptions(argv, streaming=True, save_main_session=False)
    handler = VertexAIModelHandlerJSON(
        endpoint_id=s["endpoint_id"],
        project=s["project"],
        location=s["region"],
        min_batch_size=1,
        max_batch_size=50,
        max_batch_duration_secs=2,
    )
    stamp = lambda r: {**r, "written_ms": int(time.time() * 1000)}  # noqa: E731
    p = beam.Pipeline(options=options)
    # Element time is the publish time. The order's own date travels in the message and drives the
    # rolling days and the lateness rule, so Dataflow needs no tracking subscription.
    raw = p | "read" >> beam.io.ReadFromPubSub(subscription=s["subscription"])
    out = score_stream(
        raw,
        handler,
        gcs_json_loader(s["base_features_uri"]),
        spanner_stock_loader(s["project"], s["spanner_instance"], s["spanner_database"]),
        model_version=s["model_version"],
    )
    write = dict(
        method=beam.io.WriteToBigQuery.Method.STREAMING_INSERTS,
        create_disposition=beam.io.BigQueryDisposition.CREATE_IF_NEEDED,
        write_disposition=beam.io.BigQueryDisposition.WRITE_APPEND,
    )
    out["scored"] | "scored to bq" >> beam.io.WriteToBigQuery(
        f"{s['project']}:{s['dataset']}.stream_scored", schema=SCORED_SCHEMA, **write
    )
    (
        out["dead"]
        | "stamp dead" >> beam.Map(stamp)
        | "dead to bq"
        >> beam.io.WriteToBigQuery(
            f"{s['project']}:{s['dataset']}.stream_dead_letter", schema=LETTER_SCHEMA, **write
        )
    )
    (
        out["dropped"]
        | "stamp dropped" >> beam.Map(stamp)
        | "dropped to bq"
        >> beam.io.WriteToBigQuery(
            f"{s['project']}:{s['dataset']}.stream_dropped", schema=LETTER_SCHEMA, **write
        )
    )
    out["scored"] | "risk to spanner" >> beam.ParDo(
        WriteRisk(s["project"], s["spanner_instance"], s["spanner_database"])
    )
    return p.run()
