"""The stream demo, end to end, with its proof. Run by infra/stream_demo.sh in the ops workflow.

1. Check the online endpoint has a deployed model.
2. Fresh BigQuery tables for scored events, dead letters and dropped duplicates.
3. Save the last weekly feature row per item for the workers.
4. Start the Dataflow job: one worker, Streaming Engine.
5. Replay one week of real orders into Pub/Sub, a day at a time, with duplicates and malformed
   messages at set rates, and hold back a few early events to send late. Wait until every
   message sent is accounted for before the next day.
6. Send the late events, wait, then compare what was sent with what came out.
7. Drain the job, whatever happened, and record the proof.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import random
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

from parlevel import evidence
from parlevel.config import settings
from parlevel.stream.logic import LATE_DAYS

ROOT = Path(__file__).resolve().parent.parent.parent
WEEK_START = dt.date(2026, 4, 20)  # the last full week before the planning date 2026-05-01
EVENTS = 1500
DUPLICATE_RATE = 0.03
MALFORMED_RATE = 0.01
LATE_COUNT = 15
SEED = 20261205
WAIT_LIMIT_SECONDS = 900
TOPIC = "parlevel-orders"
GCLOUD = shutil.which("gcloud") or "gcloud"


def bucket() -> str:
    return f"gs://{settings().project_id}-parlevel"


def endpoint_id() -> str:
    from google.cloud import aiplatform

    cfg = settings()
    aiplatform.init(project=cfg.project_id, location=cfg.region)
    found = aiplatform.Endpoint.list(filter='display_name="parlevel-demand"')
    if not found or not found[0].list_models():
        raise SystemExit("the endpoint has no deployed model: run the deploy-endpoint task first")
    return str(found[0].name)


def fresh_tables() -> None:
    from google.cloud import bigquery

    from parlevel.stream import pipeline

    cfg = settings()
    client = bigquery.Client(project=cfg.project_id)

    def schema(text: str) -> list[Any]:
        return [bigquery.SchemaField(f.split(":")[0], f.split(":")[1]) for f in text.split(",")]

    for name, text in (
        ("stream_scored", pipeline.SCORED_SCHEMA),
        ("stream_dead_letter", pipeline.LETTER_SCHEMA),
        ("stream_dropped", pipeline.LETTER_SCHEMA),
    ):
        ref = f"{cfg.dataset_ref}.{name}"
        client.delete_table(ref, not_found_ok=True)
        table = bigquery.Table(ref, schema=schema(text))
        table.labels = {"app": "parlevel"}
        client.create_table(table)


def save_base_features() -> tuple[str, set[str]]:
    from google.cloud import bigquery, storage

    cfg = settings()
    client = bigquery.Client(project=cfg.project_id)
    sql = f"""
      SELECT * EXCEPT (target_cases, week_start)
      FROM `{cfg.dataset_ref}.features_weekly`
      QUALIFY ROW_NUMBER() OVER (PARTITION BY item_number ORDER BY week_start DESC) = 1
    """
    rows = client.query(sql, job_config=bigquery.QueryJobConfig(maximum_bytes_billed=1024**3)).result()
    base = {r["item_number"]: {k: _plain(v) for k, v in dict(r).items()} for r in rows}
    uri = f"{bucket()}/stream/base_features.json"
    b, _, p = uri.removeprefix("gs://").partition("/")
    storage.Client().bucket(b).blob(p).upload_from_string(json.dumps(base), content_type="application/json")
    return uri, set(base)


def _plain(v: Any) -> Any:
    if isinstance(v, dt.date | dt.datetime):
        return v.isoformat()
    if hasattr(v, "__float__") and not isinstance(v, bool | int | float):
        return float(v)
    return v


def week_of_orders(items: set[str]) -> list[dict[str, Any]]:
    from google.cloud import bigquery

    cfg = settings()
    client = bigquery.Client(project=cfg.project_id)
    sql = f"""
      SELECT invoice_line_id, item_number, store_number, order_date, cases
      FROM `{cfg.dataset_ref}.orders`
      WHERE order_date BETWEEN @start AND DATE_ADD(@start, INTERVAL 6 DAY)
        AND item_number IN UNNEST(@items)
      ORDER BY FARM_FINGERPRINT(invoice_line_id)
      LIMIT {EVENTS}
    """
    job = client.query(
        sql,
        job_config=bigquery.QueryJobConfig(
            maximum_bytes_billed=1024**3,
            query_parameters=[
                bigquery.ScalarQueryParameter("start", "DATE", WEEK_START),
                bigquery.ArrayQueryParameter("items", "STRING", sorted(items)),
            ],
        ),
    )
    return [dict(r) for r in job.result()]


def plan_messages(orders: list[dict[str, Any]]) -> dict[str, Any]:
    """Splits the week into days of messages, with duplicates, malformed and held back late events."""
    rng = random.Random(SEED)  # noqa: S311  a seeded replay, not a secret
    orders = sorted(orders, key=lambda o: (o["order_date"], o["invoice_line_id"]))
    last_day = max(o["order_date"] for o in orders)  # stores do not order at weekends
    # A held back event is late by the rule only if its item has an event on the last day and the
    # held back event is more than LATE_DAYS older than that day.
    items_on_last_day = {o["item_number"] for o in orders if o["order_date"] == last_day}
    cutoff = last_day - dt.timedelta(days=LATE_DAYS + 1)
    early = [o for o in orders if o["order_date"] <= cutoff and o["item_number"] in items_on_last_day]
    late = rng.sample(early, min(LATE_COUNT, len(early)))
    late_ids = {o["invoice_line_id"] for o in late}
    main = [o for o in orders if o["invoice_line_id"] not in late_ids]
    days: dict[str, list[tuple[bytes, float]]] = {}
    unique_by_day: dict[str, int] = {}
    counts = {"unique": 0, "duplicates": 0, "malformed": 0, "late": len(late)}
    for o in main:
        day = o["order_date"].isoformat()
        payload, ts = _event(o)
        days.setdefault(day, []).append((payload, ts))
        unique_by_day[day] = unique_by_day.get(day, 0) + 1
        counts["unique"] += 1
        if rng.random() < DUPLICATE_RATE:
            days[day].append((payload, ts))
            counts["duplicates"] += 1
        if rng.random() < MALFORMED_RATE:
            days[day].append((_malformed(rng, counts["malformed"]), ts))
            counts["malformed"] += 1
    return {"days": days, "unique_by_day": unique_by_day, "late": [_event(o) for o in late], "counts": counts}


def _event(o: dict[str, Any]) -> tuple[bytes, float]:
    event_id = hashlib.sha256(str(o["invoice_line_id"]).encode()).hexdigest()[:24]
    body = {
        "event_id": event_id,
        "item_number": str(o["item_number"]),
        "event_date": o["order_date"].isoformat(),
        "cases": float(o["cases"]),
        "store": str(o["store_number"]),
        "published_ms": 0,
    }
    ts = dt.datetime.combine(o["order_date"], dt.time(12), dt.UTC).timestamp()
    return json.dumps(body).encode(), ts


def _malformed(rng: random.Random, n: int) -> bytes:
    kinds = [
        lambda: f"not json {n} {rng.random()}".encode(),
        lambda: json.dumps(
            {
                "event_id": f"bad-{n}",
                "item_number": "12A",
                "event_date": "2026-04-21",
                "cases": 1,
                "store": "1",
                "published_ms": 0,
            }
        ).encode(),
        lambda: json.dumps({"event_id": f"bad-{n}", "store": "1", "nonce": rng.random()}).encode(),
    ]
    return kinds[n % len(kinds)]()


def publish(messages: list[tuple[bytes, float]]) -> int:
    from google.cloud.pubsub_v1 import PublisherClient

    cfg = settings()
    publisher = PublisherClient()
    topic = publisher.topic_path(cfg.project_id, TOPIC)
    futures = []
    for payload, ts in messages:
        now_ms = int(time.time() * 1000)
        data = payload.replace(b'"published_ms": 0', f'"published_ms": {now_ms}'.encode())
        futures.append(publisher.publish(topic, data, event_ts=str(int(ts * 1000))))
    for f in futures:
        f.result(timeout=60)
    return len(futures)


def accounted() -> dict[str, int]:
    from google.cloud import bigquery

    cfg = settings()
    client = bigquery.Client(project=cfg.project_id)
    sql = f"""
      SELECT
        (SELECT COUNT(DISTINCT event_id) FROM `{cfg.dataset_ref}.stream_scored`) AS scored,
        (SELECT COUNT(DISTINCT id) FROM `{cfg.dataset_ref}.stream_dead_letter` WHERE STARTS_WITH(reason, 'malformed')) AS malformed,
        (SELECT COUNT(DISTINCT id) FROM `{cfg.dataset_ref}.stream_dead_letter` WHERE STARTS_WITH(reason, 'late')) AS late,
        (SELECT COUNT(DISTINCT id) FROM `{cfg.dataset_ref}.stream_dead_letter` WHERE reason = 'no feature row for item') AS no_features,
        (SELECT COUNT(*) FROM `{cfg.dataset_ref}.stream_dropped`) AS duplicates
    """
    row = next(iter(client.query(sql).result()))
    out = {k: int(row[k]) for k in ("scored", "malformed", "late", "no_features", "duplicates")}
    # Every unique event ends up scored, late or without a feature row.
    out["handled"] = out["scored"] + out["late"] + out["no_features"]
    return out


def wait_for(target: dict[str, int], deadline: float) -> dict[str, int]:
    seen = accounted()
    while time.time() < deadline:
        if all(seen[k] >= v for k, v in target.items()):
            return seen
        time.sleep(15)
        seen = accounted()
        print(f"  waiting: {seen} of {target}", flush=True)
    return seen


def latency() -> dict[str, Any]:
    from google.cloud import bigquery

    cfg = settings()
    client = bigquery.Client(project=cfg.project_id)
    sql = f"""
      SELECT APPROX_QUANTILES(scored_ms - published_ms, 100) AS q, COUNT(*) AS n
      FROM `{cfg.dataset_ref}.stream_scored`
    """
    row = next(iter(client.query(sql).result()))
    q = row["q"] or []
    return {"rows": int(row["n"]), "p50_ms": q[50] if q else None, "p95_ms": q[95] if q else None}


def risk_rows(model_version: str) -> int:
    from google.cloud import spanner

    cfg = settings()
    client = spanner.Client(project=cfg.project_id)
    db = client.instance(cfg.spanner_instance).database(cfg.spanner_database)  # type: ignore[no-untyped-call]
    with db.snapshot() as snap:
        rows = list(
            snap.execute_sql(
                "SELECT COUNT(*) FROM RiskSignals WHERE ModelVersion = @v",
                params={"v": model_version},
                param_types={"v": spanner.param_types.STRING},
            )
        )
    return int(rows[0][0])


def code_package() -> str:
    """A wheel that ships only parlevel/stream to the workers, with no dependencies.

    Built by hand (a wheel is a zip with a dist-info folder), so the runner needs no setuptools.
    """
    import base64
    import zipfile

    name, version = "parlevel_stream", "1.0"
    files = {"parlevel/__init__.py": b""}
    for module in ("__init__.py", "logic.py", "pipeline.py"):
        files[f"parlevel/stream/{module}"] = (ROOT / "parlevel" / "stream" / module).read_bytes()
    info = f"{name}-{version}.dist-info"
    files[f"{info}/METADATA"] = f"Metadata-Version: 2.1\nName: parlevel-stream\nVersion: {version}\n".encode()
    files[f"{info}/WHEEL"] = (
        b"Wheel-Version: 1.0\nGenerator: parlevel\nRoot-Is-Purelib: true\nTag: py3-none-any\n"
    )
    record = []
    for path, data in files.items():
        digest = base64.urlsafe_b64encode(hashlib.sha256(data).digest()).rstrip(b"=").decode()
        record.append(f"{path},sha256={digest},{len(data)}")
    record.append(f"{info}/RECORD,,")
    files[f"{info}/RECORD"] = ("\n".join(record) + "\n").encode()
    out = Path(tempfile.mkdtemp()) / f"{name}-{version}-py3-none-any.whl"
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as whl:
        for path, data in files.items():
            whl.writestr(path, data)
    return str(out)


def job_state(job_id: str) -> str:
    cfg = settings()
    out = subprocess.run(  # noqa: S603
        [
            GCLOUD,
            "dataflow",
            "jobs",
            "describe",
            job_id,
            f"--region={cfg.region}",
            "--format=value(currentState)",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    return out.stdout.strip()


def drain(job_id: str) -> str:
    cfg = settings()
    subprocess.run([GCLOUD, "dataflow", "jobs", "drain", job_id, f"--region={cfg.region}"], check=False)  # noqa: S603
    deadline = time.time() + 900
    state = job_state(job_id)
    while time.time() < deadline and state not in (
        "JOB_STATE_DRAINED",
        "JOB_STATE_CANCELLED",
        "JOB_STATE_FAILED",
    ):
        time.sleep(20)
        state = job_state(job_id)
    if state not in ("JOB_STATE_DRAINED", "JOB_STATE_CANCELLED", "JOB_STATE_FAILED"):
        subprocess.run([GCLOUD, "dataflow", "jobs", "cancel", job_id, f"--region={cfg.region}"], check=False)  # noqa: S603
        state = "cancelled after drain timeout"
    return state


def job_metrics(job_id: str) -> dict[str, float]:
    cfg = settings()
    out = subprocess.run(  # noqa: S603
        [
            GCLOUD,
            "dataflow",
            "metrics",
            "list",
            job_id,
            f"--region={cfg.region}",
            "--source=service",
            "--format=json",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    wanted = {"TotalVcpuTime", "TotalMemoryUsage", "TotalStreamingDataProcessed", "TotalShuffleDataProcessed"}
    found: dict[str, float] = {}
    for m in json.loads(out.stdout or "[]"):
        name = m.get("name", {}).get("name")
        if name in wanted and "scalar" in m:
            found[name] = float(m["scalar"])
    return found


def main() -> int:
    from parlevel.model import train_job
    from parlevel.stream import pipeline

    cfg = settings()
    train_job.grant_bucket("parlevel-dataflow")
    endpoint = endpoint_id()
    fresh_tables()
    base_uri, items = save_base_features()
    plan = plan_messages(week_of_orders(items))
    counts = plan["counts"]
    stamp = int(time.time())
    model_version = f"stream-endpoint-{endpoint}"[:60]
    argv = [
        "--runner=DataflowRunner",
        f"--project={cfg.project_id}",
        f"--region={cfg.region}",
        f"--temp_location={bucket()}/dataflow/temp",
        f"--staging_location={bucket()}/dataflow/staging",
        f"--service_account_email=parlevel-dataflow@{cfg.project_id}.iam.gserviceaccount.com",
        f"--job_name=parlevel-stream-{stamp}",
        "--num_workers=1",
        "--max_num_workers=1",
        "--autoscaling_algorithm=NONE",
        "--enable_streaming_engine",
        "--machine_type=n1-standard-2",
        "--labels=app=parlevel",
        f"--extra_package={code_package()}",
    ]
    s = {
        "project": cfg.project_id,
        "region": cfg.region,
        "endpoint_id": endpoint,
        "subscription": f"projects/{cfg.project_id}/subscriptions/{TOPIC}-dataflow",
        "base_features_uri": base_uri,
        "spanner_instance": cfg.spanner_instance,
        "spanner_database": cfg.spanner_database,
        "dataset": cfg.bq_dataset,
        "model_version": model_version,
    }
    # Messages left in the subscription by an earlier run would be counted twice. Seeking to now
    # acknowledges everything already there.
    subprocess.run(  # noqa: S603
        [
            GCLOUD,
            "pubsub",
            "subscriptions",
            "seek",
            f"{TOPIC}-dataflow",
            f"--time={dt.datetime.now(dt.UTC).isoformat()}",
        ],
        check=True,
    )
    result = pipeline.run(argv, s)
    job_id = result.job_id()
    print(f"dataflow job {job_id}", flush=True)
    proof: dict[str, Any] = {
        "job": job_id,
        "sent": counts,
        "rates": {"duplicate": DUPLICATE_RATE, "malformed": MALFORMED_RATE},
    }
    try:
        started = time.time()
        while job_state(job_id) != "JOB_STATE_RUNNING" and time.time() - started < 600:
            time.sleep(15)
        proof["seconds_to_running"] = round(time.time() - started)
        # One malformed probe message: once its dead letter lands, workers are processing, so the
        # latency below measures the running job and not worker start up.
        publish([(_malformed(random.Random(SEED), 0), time.time())])  # noqa: S311  seeded, not a secret
        counts["malformed"] += 1
        probe = wait_for({"malformed": 1}, time.time() + 900)
        proof["seconds_to_first_output"] = round(time.time() - started)
        print(f"probe: {probe}", flush=True)
        deadline = time.time() + WAIT_LIMIT_SECONDS
        handled = 0
        for day in sorted(plan["days"]):
            batch = plan["days"][day]
            publish(batch)
            handled += plan["unique_by_day"][day]
            seen = wait_for({"handled": handled}, deadline)
            print(f"day {day}: sent {len(batch)}, seen {seen}", flush=True)
        seen = wait_for(
            {
                "scored": counts["unique"],
                "malformed": counts["malformed"],
                "duplicates": counts["duplicates"],
            },
            deadline,
        )
        publish(plan["late"])
        seen = wait_for({"late": counts["late"]}, deadline)
        time.sleep(30)  # anything still in flight lands, so the comparison is not cut short
        seen = accounted()
        proof["out"] = seen
        proof["latency"] = latency()
        proof["risk_rows_written"] = risk_rows(model_version)
    finally:
        proof["final_state"] = drain(job_id)
        proof["job_metrics"] = job_metrics(job_id)
    out = proof.get("out", {})
    checks = {
        "unique_equals_scored": out.get("scored") == counts["unique"],
        "duplicates_sent_equals_dropped": out.get("duplicates") == counts["duplicates"],
        "malformed_sent_equals_dead_letters": out.get("malformed") == counts["malformed"],
        "late_sent_equals_late_dead_letters": out.get("late") == counts["late"],
        "no_unexpected_dead_letters": out.get("no_features") == 0,
    }
    proof["checks"] = checks
    print(json.dumps(proof, indent=2, default=str))
    evidence.record(
        "stream_proof",
        status="ran_on_gcp",
        raw_name=f"stream-proof-{stamp}.json",
        raw_payload=proof,
        numbers={
            "events_unique": counts["unique"],
            "events_scored": out.get("scored"),
            "duplicates_sent": counts["duplicates"],
            "duplicates_dropped": out.get("duplicates"),
            "malformed_sent": counts["malformed"],
            "dead_letters_malformed": out.get("malformed"),
            "late_sent": counts["late"],
            "late_dead_letters": out.get("late"),
            "latency_p50_ms": (proof.get("latency") or {}).get("p50_ms"),
            "latency_p95_ms": (proof.get("latency") or {}).get("p95_ms"),
            "all_counts_reconcile": all(checks.values()),
            "final_state": proof["final_state"],
        },
        resources=[f"projects/{cfg.project_id}/locations/{cfg.region}/jobs/{job_id}"],
        workflow_run=os.environ.get("PARLEVEL_WORKFLOW_RUN"),
    )
    return 0 if all(checks.values()) else 1


if __name__ == "__main__":
    sys.exit(main())
