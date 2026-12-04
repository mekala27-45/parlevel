"""Managed training and tuning on Agent Platform (formerly Vertex AI) custom jobs, on processors only.

  python -m parlevel.model.train_job          build features, one training job, record the report
  python -m parlevel.model.train_job --tune   eight trials, two at a time, on the gradient boosting model

The job runs our own code in a public python image and installs pinned packages at start, so the
model is trained and served with the same scikit-learn version. No image build step is needed.
"""

from __future__ import annotations

import argparse
import io
import json
import os
import tarfile
import time
from pathlib import Path
from typing import Any

from parlevel import evidence
from parlevel.config import settings

ROOT = Path(__file__).resolve().parent.parent.parent
IMAGE = "python:3.12-slim"
PACKAGES = "scikit-learn==1.9.1 numpy pandas pyarrow db-dtypes joblib google-cloud-bigquery google-cloud-storage cloudml-hypertune"
MACHINE = "n1-standard-4"
BUNDLE_FILES = [
    "parlevel/__init__.py",
    "parlevel/model/__init__.py",
    "parlevel/model/core.py",
    "parlevel/model/task.py",
    "parlevel/model/serve.py",
]


def bucket() -> str:
    return f"gs://{settings().project_id}-parlevel"


def upload_bundle() -> str:
    from google.cloud import storage

    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        for rel in BUNDLE_FILES:
            tar.add(ROOT / rel, arcname=rel)
    name = f"code/model-{int(time.time())}.tar.gz"
    storage.Client().bucket(bucket().removeprefix("gs://")).blob(name).upload_from_string(buf.getvalue())
    return f"{bucket()}/{name}"


def bootstrap_script(bundle_uri: str, module: str) -> str:
    """Shell that installs packages, unpacks our code from Cloud Storage and runs a module."""
    return (
        f"pip install -q --no-cache-dir {PACKAGES} && "
        'python -c "import io,tarfile,sys; from google.cloud import storage; '
        f"b,_,p='{bundle_uri}'.removeprefix('gs://').partition('/'); "
        "tarfile.open(fileobj=io.BytesIO(storage.Client().bucket(b).blob(p).download_as_bytes())).extractall('/app')\" && "
        f'cd /app && python -m {module} "$@"'
    )


def worker_pool(bundle_uri: str, args: list[str]) -> list[dict[str, Any]]:
    return [
        {
            "machine_spec": {"machine_type": MACHINE},
            "replica_count": 1,
            "container_spec": {
                "image_uri": IMAGE,
                "command": ["bash", "-c", bootstrap_script(bundle_uri, "parlevel.model.task"), "task"],
                "args": args,
            },
        }
    ]


def read_json(gcs_uri: str) -> dict[str, Any]:
    from google.cloud import storage

    b, _, p = gcs_uri.removeprefix("gs://").partition("/")
    return dict(json.loads(storage.Client().bucket(b).blob(p).download_as_text()))


def build_features() -> None:
    from parlevel.data import bq

    bq.run("f01_features")


def train(bundle_uri: str) -> dict[str, Any]:
    from google.cloud import aiplatform

    cfg = settings()
    stamp = int(time.time())
    model_dir = f"{bucket()}/models/demand-{stamp}"
    args = [
        "--project",
        cfg.project_id,
        "--table",
        f"{cfg.dataset_ref}.features_weekly",
        "--model-dir",
        model_dir,
    ]
    job = aiplatform.CustomJob(
        display_name=f"parlevel-train-{stamp}",
        worker_pool_specs=worker_pool(bundle_uri, args),
        staging_bucket=f"{bucket()}/staging",
        labels={"app": "parlevel"},
    )
    started = time.monotonic()
    job.run(service_account=f"parlevel-pipeline@{cfg.project_id}.iam.gserviceaccount.com", sync=True)
    return {
        "job": job.resource_name,
        "state": str(job.state),
        "minutes": round((time.monotonic() - started) / 60, 1),
        "model_dir": model_dir,
        "metrics": read_json(f"{model_dir}/metrics.json"),
    }


def tune(bundle_uri: str) -> dict[str, Any]:
    from google.cloud import aiplatform
    from google.cloud.aiplatform import hyperparameter_tuning as hpt

    cfg = settings()
    stamp = int(time.time())
    base = aiplatform.CustomJob(
        display_name=f"parlevel-trial-{stamp}",
        worker_pool_specs=worker_pool(
            bundle_uri, ["--project", cfg.project_id, "--table", f"{cfg.dataset_ref}.features_weekly"]
        ),
        staging_bucket=f"{bucket()}/staging",
        labels={"app": "parlevel"},
    )
    job = aiplatform.HyperparameterTuningJob(
        display_name=f"parlevel-tune-{stamp}",
        custom_job=base,
        metric_spec={"val_wape": "minimize"},
        parameter_spec={
            "learning_rate": hpt.DoubleParameterSpec(min=0.02, max=0.2, scale="log"),
            "max_leaf_nodes": hpt.IntegerParameterSpec(min=15, max=63, scale="linear"),
            "min_samples_leaf": hpt.IntegerParameterSpec(min=20, max=200, scale="log"),
        },
        max_trial_count=8,
        parallel_trial_count=2,
        labels={"app": "parlevel"},
    )
    started = time.monotonic()
    job.run(service_account=f"parlevel-pipeline@{cfg.project_id}.iam.gserviceaccount.com", sync=True)
    trials = [
        {
            "id": t.id,
            "params": {p.parameter_id: p.value for p in t.parameters},
            "val_wape": t.final_measurement.metrics[0].value if t.final_measurement.metrics else None,
        }
        for t in job.trials
    ]
    best = min((t for t in trials if t["val_wape"] is not None), key=lambda t: t["val_wape"], default=None)
    return {
        "job": job.resource_name,
        "minutes": round((time.monotonic() - started) / 60, 1),
        "trials": trials,
        "best": best,
    }


def grant_bucket(identity: str) -> None:
    """The job identity reads code and writes models in our bucket, and nothing outside it."""
    from google.cloud import storage

    b = storage.Client().bucket(bucket().removeprefix("gs://"))
    policy = b.get_iam_policy(requested_policy_version=3)
    member = f"serviceAccount:{identity}@{settings().project_id}.iam.gserviceaccount.com"
    if not any(
        member in binding["members"] and binding["role"] == "roles/storage.objectAdmin"
        for binding in policy.bindings
    ):
        policy.bindings.append({"role": "roles/storage.objectAdmin", "members": {member}})
        b.set_iam_policy(policy)


def main() -> None:
    from google.cloud import aiplatform

    parser = argparse.ArgumentParser()
    parser.add_argument("--tune", action="store_true")
    parser.add_argument("--record-existing", default="", help="custom job name whose evidence push failed")
    args = parser.parse_args()
    cfg = settings()
    aiplatform.init(project=cfg.project_id, location=cfg.region, staging_bucket=f"{bucket()}/staging")
    grant_bucket("parlevel-pipeline")
    if args.record_existing:
        from google.cloud import storage

        blobs = storage.Client().list_blobs(bucket().removeprefix("gs://"), prefix="models/demand-")
        newest = max((b.name for b in blobs if b.name.endswith("/metrics.json")), default="")
        model_dir = f"{bucket()}/{newest.rsplit('/', 1)[0]}"
        record_training(
            {
                "job": args.record_existing,
                "state": "JobState.JOB_STATE_SUCCEEDED",
                "minutes": None,
                "model_dir": model_dir,
                "metrics": read_json(f"{model_dir}/metrics.json"),
                "note": "recorded from the job outputs after the first evidence push was refused",
            }
        )
        return
    if not args.tune:
        build_features()
    bundle_uri = upload_bundle()
    if args.tune:
        out = tune(bundle_uri)
        print(json.dumps(out, indent=2, default=str))
        evidence.record(
            "tuning_job",
            status="ran_on_gcp",
            raw_name="tuning-job.json",
            raw_payload=out,
            numbers={"trials": len(out["trials"]), "best_val_wape": (out["best"] or {}).get("val_wape")},
            resources=[out["job"]],
            workflow_run=os.environ.get("PARLEVEL_WORKFLOW_RUN"),
        )
        return
    record_training(train(bundle_uri))


def record_training(out: dict[str, Any]) -> None:
    m = out["metrics"]
    print(json.dumps(m, indent=2, default=str))
    (ROOT / "infra" / "model.env").write_text(f"PARLEVEL_MODEL_DIR={out['model_dir']}\n", "utf-8")
    evidence.record(
        "managed_training",
        status="ran_on_gcp",
        raw_name="training-job.json",
        raw_payload=out,
        numbers={
            "best": m["best"],
            "test_wape": m["test"]["model"]["wape"],
            "test_wape_same_week_last_year": m["test"]["baselines"]["same_week_last_year"]["wape"],
            "test_bias": m["test"]["model"]["bias"],
            "minutes": out["minutes"],
        },
        resources=[out["job"], out["model_dir"]],
        workflow_run=os.environ.get("PARLEVEL_WORKFLOW_RUN"),
    )


if __name__ == "__main__":
    main()
