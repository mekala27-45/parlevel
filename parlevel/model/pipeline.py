"""The demand model pipeline on Agent Platform Pipelines (formerly Vertex AI Pipelines), KFP 2.

  python -m parlevel.model.pipeline run       compile, submit, wait, record the evidence
  python -m parlevel.model.pipeline step NAME  one step, run inside a pipeline container

Graph: validate -> (if the data passes) train -> gate -> (if the gate promotes) register.

validate  schema, missing rates, drift against the deciles the last run saved, and the leak
          check (every feature from weeks before the target week)
train     the same training code as the managed job, with the best parameters from the tuning job
gate      promote only if validation WAPE beats same week last year by the margin and is no worse
          than the current champion's validation WAPE
register  a new version of parlevel-demand in the Model Registry, and the champion pointer moves

Every step runs our code in the public python image with pinned packages, like the training job.
Each step writes its result as JSON to the run folder in Cloud Storage and returns one word to
the graph. The run records its parameters, the data snapshot time and the commit.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import sys
import time
from pathlib import Path
from typing import Any

from parlevel import evidence
from parlevel.config import settings
from parlevel.model import train_job

ROOT = Path(__file__).resolve().parent.parent.parent
PIPELINE_NAME = "parlevel-demand"
MARGIN = 0.05
REGISTRY_PACKAGES = "google-cloud-aiplatform==1.*"
BUNDLE_FILES = [
    *train_job.BUNDLE_FILES,
    "parlevel/model/checks.py",
    "parlevel/model/pipeline.py",
    "parlevel/model/train_job.py",
    "parlevel/config.py",
    "parlevel/evidence.py",
]


# ---------- Cloud Storage helpers, used inside the steps ----------


def _blob(uri: str) -> Any:
    from google.cloud import storage

    b, _, p = uri.removeprefix("gs://").partition("/")
    return storage.Client().bucket(b).blob(p)


def write_json(uri: str, payload: Any) -> None:
    _blob(uri).upload_from_string(json.dumps(payload, indent=2, default=str), content_type="application/json")


def read_json(uri: str) -> Any:
    blob = _blob(uri)
    return json.loads(blob.download_as_text()) if blob.exists() else None


# ---------- the steps ----------


def step_validate(project: str, table: str, as_of: str, run_dir: str, state_dir: str) -> str:
    from parlevel.model import checks, task

    frame = task.load_features(project, table)
    previous = read_json(f"{state_dir}/last_stats.json")
    result = {
        "rows": len(frame),
        "items": int(frame["item_number"].nunique()),
        "snapshot_read_at": dt.datetime.now(dt.UTC).isoformat(),
        "schema": checks.schema(frame),
        "missing": checks.missing_rates(frame),
        "drift": checks.drift(frame, previous),
        "leakage": checks.leakage(frame, as_of),
    }
    result["ok"] = all(result[k]["ok"] for k in ("schema", "missing", "drift", "leakage"))
    write_json(f"{run_dir}/validate.json", result)
    if result["ok"]:
        write_json(f"{state_dir}/last_stats.json", checks.stats(frame))
    return "pass" if result["ok"] else "fail"


def step_train(project: str, table: str, run_dir: str, params_b64: str) -> str:
    import base64

    from parlevel.model import task

    params = base64.b64decode(params_b64).decode()
    task.main(["--project", project, "--table", table, "--model-dir", f"{run_dir}/model", "--params", params])
    return "trained"


def step_gate(run_dir: str, state_dir: str, margin: float) -> str:
    from parlevel.model import core

    metrics = read_json(f"{run_dir}/model/metrics.json")
    best = metrics["best"]
    candidate_wape = float(metrics["validation"][best]["wape"])
    baseline_wape = float(metrics["validation"]["baselines"]["same_week_last_year"]["wape"])
    champion = read_json(f"{state_dir}/champion.json")
    champion_wape = float(champion["validation_wape"]) if champion else None
    verdict = core.gate(candidate_wape, baseline_wape, champion_wape, margin=margin)
    verdict["candidate"] = best
    verdict["champion"] = champion
    write_json(f"{run_dir}/gate.json", verdict)
    return "promote" if verdict["promote"] else "hold"


def step_register(project: str, region: str, run_dir: str, state_dir: str, image: str, bundle: str) -> str:
    from google.cloud import aiplatform

    aiplatform.init(project=project, location=region)
    existing = aiplatform.Model.list(filter='display_name="parlevel-demand"', order_by="create_time")
    parent = existing[0].resource_name if existing else None
    model = aiplatform.Model.upload(
        display_name="parlevel-demand",
        parent_model=parent,
        is_default_version=True,
        artifact_uri=f"{run_dir}/model",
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
        labels={"app": "parlevel", "source": "pipeline"},
        version_description=f"promoted by the pipeline gate, run folder {run_dir}",
    )
    metrics = read_json(f"{run_dir}/model/metrics.json")
    champion = {
        "model": model.resource_name,
        "version": model.version_id,
        "model_dir": f"{run_dir}/model",
        "validation_wape": metrics["validation"][metrics["best"]]["wape"],
        "promoted_at": dt.datetime.now(dt.UTC).isoformat(),
    }
    write_json(f"{state_dir}/champion.json", champion)
    write_json(f"{run_dir}/register.json", champion)
    return "registered"


STEPS = {"validate": step_validate, "train": step_train, "gate": step_gate, "register": step_register}


def step_main(argv: list[str]) -> None:
    """Inside a container: python -m parlevel.model.pipeline step NAME RESULT_PATH key=value ..."""
    name, result_path, *pairs = argv
    kwargs: dict[str, Any] = dict(p.split("=", 1) for p in pairs)
    if "margin" in kwargs:
        kwargs["margin"] = float(kwargs["margin"])
    word = STEPS[name](**kwargs)
    Path(result_path).parent.mkdir(parents=True, exist_ok=True)
    Path(result_path).write_text(word, "utf-8")
    print(f"step {name}: {word}")


# ---------- the graph ----------


def container_script(packages: str) -> str:
    """$1 bundle, $2 step name, $3 result path, $4 the step's key=value pairs."""
    return (
        f"pip install -q --no-cache-dir {train_job.PACKAGES} pyyaml pydantic {packages} && "
        'python -c "import io,tarfile,sys; from google.cloud import storage; '
        "b,_,p=sys.argv[1].removeprefix('gs://').partition('/'); "
        "tarfile.open(fileobj=io.BytesIO(storage.Client().bucket(b).blob(p).download_as_bytes())).extractall('/app')\" "
        '"$1" && cd /app && python -m parlevel.model.pipeline step "$2" "$3" $4'
    )


def compile_pipeline(path: Path) -> None:
    from kfp import compiler, dsl

    # This module uses postponed annotations, which KFP cannot read, so the component and
    # pipeline signatures are given as real objects.
    def op(step: str, packages: str = "") -> Any:
        script = container_script(packages)

        def run_step(bundle, step_args, result):  # type: ignore[no-untyped-def]
            return dsl.ContainerSpec(
                image=train_job.IMAGE,
                command=["bash", "-c", script, "_"],
                args=[bundle, step, result, step_args],
            )

        run_step.__name__ = run_step.__qualname__ = step
        run_step.__annotations__ = {"bundle": str, "step_args": str, "result": dsl.OutputPath(str)}
        return dsl.container_component(run_step)

    validate_op, train_op, gate_op = op("validate"), op("train"), op("gate")
    register_op = op("register", REGISTRY_PACKAGES)

    def demand_pipeline(bundle, validate_args, train_args, gate_args, register_args):  # type: ignore[no-untyped-def]
        validate = validate_op(bundle=bundle, step_args=validate_args).set_display_name("validate")
        validate.set_caching_options(False)
        with dsl.If(validate.outputs["result"] == "pass", name="data-passed"):
            train = train_op(bundle=bundle, step_args=train_args).set_display_name("train")
            train.set_caching_options(False)
            gate = gate_op(bundle=bundle, step_args=gate_args).set_display_name("gate").after(train)
            gate.set_caching_options(False)
            with dsl.If(gate.outputs["result"] == "promote", name="gate-promoted"):
                register = register_op(bundle=bundle, step_args=register_args).set_display_name("register")
                register.set_caching_options(False)

    demand_pipeline.__annotations__ = {
        k: str for k in ("bundle", "validate_args", "train_args", "gate_args", "register_args")
    }
    pipeline = dsl.pipeline(name=PIPELINE_NAME, description="validate, train, gate, register")(
        demand_pipeline
    )
    compiler.Compiler().compile(pipeline, str(path))


def _pairs(**kwargs: Any) -> str:
    for key, value in kwargs.items():
        if " " in str(value):
            raise ValueError(f"{key} must not contain spaces")
    return " ".join(f"{k}={v}" for k, v in kwargs.items())


def seed_champion(state_dir: str) -> dict[str, Any]:
    """The first pipeline run competes with the model the managed training job produced."""
    from parlevel.model import endpoint

    current = read_json(f"{state_dir}/champion.json")
    if current:
        return dict(current)
    model_dir = endpoint.model_dir()
    metrics = read_json(f"{model_dir}/metrics.json")
    champion = {
        "model_dir": model_dir,
        "validation_wape": metrics["validation"][metrics["best"]]["wape"],
        "seeded_from": "the managed training job (infra/model.env)",
    }
    write_json(f"{state_dir}/champion.json", champion)
    return champion


def run() -> dict[str, Any]:
    import base64

    from google.cloud import aiplatform

    from parlevel.data import bq

    cfg = settings()
    bucket = train_job.bucket()
    aiplatform.init(project=cfg.project_id, location=cfg.region, staging_bucket=f"{bucket}/staging")
    train_job.grant_bucket("parlevel-pipeline")
    stamp = int(time.time())
    run_dir = f"{bucket}/pipeline/runs/{stamp}"
    state_dir = f"{bucket}/pipeline/state"
    table = f"{cfg.dataset_ref}.features_weekly"
    as_of = bq.as_of_date().isoformat()
    champion_before = seed_champion(state_dir)
    tuned = json.loads((ROOT / "evidence" / "runs" / "tuning-job.json").read_text("utf-8"))["best"]["params"]
    params = {"gbm": {k: (int(v) if k != "learning_rate" else float(v)) for k, v in tuned.items()}}
    params_b64 = base64.b64encode(json.dumps(params).encode()).decode()
    bundle = upload_bundle()
    image = f"{cfg.region}-docker.pkg.dev/{cfg.project_id}/parlevel/python:3.12-slim"
    template = ROOT / "evidence" / "runs" / "pipeline-spec.json"
    compile_pipeline(template)
    values = {
        "bundle": bundle,
        "validate_args": _pairs(
            project=cfg.project_id, table=table, as_of=as_of, run_dir=run_dir, state_dir=state_dir
        ),
        "train_args": _pairs(project=cfg.project_id, table=table, run_dir=run_dir, params_b64=params_b64),
        "gate_args": _pairs(run_dir=run_dir, state_dir=state_dir, margin=MARGIN),
        "register_args": _pairs(
            project=cfg.project_id,
            region=cfg.region,
            run_dir=run_dir,
            state_dir=state_dir,
            image=image,
            bundle=bundle,
        ),
    }
    job = aiplatform.PipelineJob(
        display_name=f"{PIPELINE_NAME}-{stamp}",
        template_path=str(template),
        pipeline_root=f"{bucket}/pipeline-root",
        parameter_values=values,
        enable_caching=False,
        labels={"app": "parlevel"},
    )
    started = time.monotonic()
    job.submit(service_account=f"parlevel-pipeline@{cfg.project_id}.iam.gserviceaccount.com")
    job.wait()
    return {
        "pipeline_job": job.resource_name,
        "state": getattr(job.state, "name", str(job.state)),
        "minutes": round((time.monotonic() - started) / 60, 1),
        "commit": os.environ.get("GITHUB_SHA", ""),
        "parameters": {"as_of": as_of, "table": table, "margin": MARGIN, "params": params},
        "run_dir": run_dir,
        "champion_before": champion_before,
        "validate": read_json(f"{run_dir}/validate.json"),
        "gate": read_json(f"{run_dir}/gate.json"),
        "register": read_json(f"{run_dir}/register.json"),
    }


def upload_bundle() -> str:
    import io
    import tarfile

    from google.cloud import storage

    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        for rel in BUNDLE_FILES:
            tar.add(ROOT / rel, arcname=rel)
    name = f"code/pipeline-{int(time.time())}.tar.gz"
    storage.Client().bucket(train_job.bucket().removeprefix("gs://")).blob(name).upload_from_string(
        buf.getvalue()
    )
    return f"{train_job.bucket()}/{name}"


def record(out: dict[str, Any]) -> None:
    validate = out.get("validate") or {}
    gate = out.get("gate") or {}
    register = out.get("register") or {}
    print(json.dumps({k: out[k] for k in ("state", "minutes", "run_dir")}, indent=2))
    print(
        json.dumps(
            {"validate_ok": validate.get("ok"), "gate": gate, "register": register}, indent=2, default=str
        )
    )
    workflow = os.environ.get("PARLEVEL_WORKFLOW_RUN")
    evidence.record(
        "pipeline_gate",
        status="ran_on_gcp",
        raw_name=f"pipeline-run-{out['run_dir'].rsplit('/', 1)[1]}.json",
        raw_payload=out,
        numbers={
            "data_checks_passed": validate.get("ok"),
            "candidate_validation_wape": gate.get("candidate_wape"),
            "same_week_last_year_wape": gate.get("baseline_wape"),
            "champion_validation_wape": gate.get("champion_wape"),
            "margin": gate.get("margin"),
            "promoted": gate.get("promote"),
            "registered_version": register.get("version"),
            "minutes": out["minutes"],
        },
        resources=[r for r in (out["pipeline_job"], register.get("model")) if r],
        workflow_run=workflow,
    )
    leak = validate.get("leakage")
    if leak:
        evidence.record(
            "features_no_leak",
            status="ran_on_gcp",
            raw_name=f"features-leak-check-{out['run_dir'].rsplit('/', 1)[1]}.json",
            raw_payload={
                "leakage": leak,
                "missing": validate.get("missing"),
                "drift": validate.get("drift"),
                "rows": validate.get("rows"),
                "items": validate.get("items"),
            },
            numbers={
                "rows_checked": leak["rows_checked"],
                "lag_1_mismatches": leak["lag_1_mismatches"],
                "lag_52_mismatches": leak["lag_52_mismatches"],
                "mean_4_mismatches": leak["mean_4_mismatches"],
                "last_target_week": leak["last_target_week"],
                "passed": leak["ok"],
            },
            resources=[f"{settings().dataset_ref}.features_weekly"],
            workflow_run=workflow,
        )


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv and argv[0] == "step":
        step_main(argv[1:])
        return 0
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=["run", "compile"])
    args = parser.parse_args(argv)
    if args.command == "compile":
        compile_pipeline(ROOT / "evidence" / "runs" / "pipeline-spec.json")
        return 0
    out = run()
    record(out)
    return 0 if out["state"].endswith("SUCCEEDED") else 1


if __name__ == "__main__":
    sys.exit(main())
