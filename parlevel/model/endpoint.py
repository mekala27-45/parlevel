"""Register the trained model, deploy it to an online endpoint, and run the parity test.

python -m parlevel.model.endpoint deploy   upload to the Model Registry, deploy with one replica
python -m parlevel.model.endpoint parity   send the saved rows to the endpoint and compare
python -m parlevel.model.endpoint undeploy remove every deployed model (down.sh does this too)
"""

from __future__ import annotations

import os
import sys
import time
from pathlib import Path
from typing import Any

from parlevel import evidence
from parlevel.config import settings
from parlevel.model import train_job

ROOT = Path(__file__).resolve().parent.parent.parent
ENDPOINT_NAME = "parlevel-demand"
SERVE_MACHINE = "n1-standard-2"


def model_dir() -> str:
    if os.environ.get("PARLEVEL_MODEL_DIR"):
        return os.environ["PARLEVEL_MODEL_DIR"]
    return (ROOT / "infra" / "model.env").read_text(encoding="utf-8").strip().split("=", 1)[1]


def _init() -> Any:
    from google.cloud import aiplatform

    cfg = settings()
    aiplatform.init(
        project=cfg.project_id, location=cfg.region, staging_bucket=f"{train_job.bucket()}/staging"
    )
    return aiplatform


def endpoint(aiplatform: Any) -> Any:
    found = aiplatform.Endpoint.list(filter=f'display_name="{ENDPOINT_NAME}"')
    if found:
        return found[0]
    return aiplatform.Endpoint.create(display_name=ENDPOINT_NAME, labels={"app": "parlevel"})


def mirror_image() -> str:
    """Endpoints accept only Artifact Registry images, so copy the public python image into ours."""
    import shutil
    import subprocess

    cfg = settings()
    target = f"{cfg.region}-docker.pkg.dev/{cfg.project_id}/parlevel/python:3.12-slim"
    docker = shutil.which("docker") or "docker"
    gcloud = shutil.which("gcloud") or "gcloud"
    for cmd in (
        [gcloud, "auth", "configure-docker", f"{cfg.region}-docker.pkg.dev", "--quiet"],
        [docker, "pull", train_job.IMAGE],
        [docker, "tag", train_job.IMAGE, target],
        [docker, "push", target],
    ):
        subprocess.run(cmd, check=True)  # noqa: S603
    return target


def deploy() -> None:
    aiplatform = _init()
    cfg = settings()
    directory = model_dir()
    bundle = train_job.upload_bundle()
    image = mirror_image()
    model = aiplatform.Model.upload(
        display_name="parlevel-demand",
        artifact_uri=directory,
        serving_container_image_uri=image,
        serving_container_command=[
            "bash",
            "-c",
            train_job.bootstrap_script(bundle, "parlevel.model.serve"),
            "serve",
        ],
        serving_container_predict_route="/predict",
        serving_container_health_route="/health",
        serving_container_ports=[8080],
        labels={"app": "parlevel"},
        description="Weekly demand model, personal project",
    )
    ep = endpoint(aiplatform)
    started = time.monotonic()
    ep.deploy(
        model=model,
        machine_type=SERVE_MACHINE,
        min_replica_count=1,
        max_replica_count=1,
        service_account=f"parlevel-pipeline@{cfg.project_id}.iam.gserviceaccount.com",
        sync=True,
    )
    minutes = round((time.monotonic() - started) / 60, 1)
    print(f"deployed {model.resource_name} to {ep.resource_name} in {minutes} min")
    (ROOT / "infra" / "endpoint.env").write_text(f"PARLEVEL_ENDPOINT={ep.resource_name}\n", "utf-8")
    evidence.record(
        "registry_endpoint",
        status="ran_on_gcp",
        raw_name="endpoint-deploy.json",
        raw_payload={
            "model": model.resource_name,
            "endpoint": ep.resource_name,
            "model_dir": directory,
            "machine": SERVE_MACHINE,
            "deploy_minutes": minutes,
        },
        numbers={"deploy_minutes": minutes, "replicas": 1},
        resources=[model.resource_name, ep.resource_name],
        workflow_run=os.environ.get("PARLEVEL_WORKFLOW_RUN"),
        note="registry and endpoint ran; the pipeline gate is recorded separately when the pipeline runs",
    )


def parity() -> None:
    aiplatform = _init()
    saved = train_job.read_json(f"{model_dir()}/parity.json")
    ep = endpoint(aiplatform)
    started = time.monotonic()
    served = list(ep.predict(instances=saved["instances"]).predictions)
    ms = round((time.monotonic() - started) * 1000)
    pairs = [
        {"training": t, "endpoint": float(s), "abs_diff": abs(t - float(s))}
        for t, s in zip(saved["predictions"], served, strict=True)
    ]
    ok = all(p["abs_diff"] <= 1e-6 * max(1.0, abs(p["training"])) for p in pairs)
    print(pairs, "parity", "passed" if ok else "FAILED")
    evidence.record(
        "parity_test",
        status="ran_on_gcp",
        raw_name="parity-test.json",
        raw_payload={"pairs": pairs, "endpoint": ep.resource_name, "latency_ms": ms, "passed": ok},
        numbers={
            "rows": len(pairs),
            "passed": ok,
            "max_abs_diff": max(p["abs_diff"] for p in pairs),
            "latency_ms": ms,
        },
        resources=[ep.resource_name],
        workflow_run=os.environ.get("PARLEVEL_WORKFLOW_RUN"),
    )
    if not ok:
        raise SystemExit("training and serving disagree")


def undeploy() -> None:
    aiplatform = _init()
    for ep in aiplatform.Endpoint.list(filter=f'display_name="{ENDPOINT_NAME}"'):
        ep.undeploy_all()
        print(f"undeployed everything from {ep.resource_name}")


if __name__ == "__main__":
    {"deploy": deploy, "parity": parity, "undeploy": undeploy}[sys.argv[1]]()
