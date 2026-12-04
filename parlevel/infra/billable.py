"""List Parlevel resources that bill while idle. Used by down.sh and the sentinel workflow.

Each check shells out to gcloud, so it runs wherever gcloud is signed in: Cloud Shell or a
workflow after workload identity federation. The rules for what counts as billing while
idle live in plain functions so they can be tested without a cloud.
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from dataclasses import asdict, dataclass
from typing import Any

from parlevel.config import settings


@dataclass(frozen=True)
class Billable:
    kind: str
    name: str
    reason: str
    approx_usd_per_hour: float


def _gcloud_json(args: list[str]) -> list[dict[str, Any]]:
    gcloud = shutil.which("gcloud")
    if gcloud is None:
        raise RuntimeError("gcloud is not on PATH")
    out = subprocess.run(  # noqa: S603
        [gcloud, *args, "--format=json"], capture_output=True, text=True, check=False
    )
    if out.returncode != 0:
        print(f"warning: gcloud {' '.join(args)} failed: {out.stderr.strip()[:200]}", file=sys.stderr)
        return []
    parsed = json.loads(out.stdout or "[]")
    return parsed if isinstance(parsed, list) else [parsed]


def endpoints_billing(endpoints: list[dict[str, Any]]) -> list[Billable]:
    found = []
    for ep in endpoints:
        for model in ep.get("deployedModels") or []:
            replicas = (model.get("dedicatedResources") or {}).get("minReplicaCount", 1)
            found.append(
                Billable(
                    "endpoint",
                    f"{ep.get('displayName')}/{model.get('id')}",
                    f"deployed model with {replicas} replica(s)",
                    0.11 * float(replicas),
                )
            )
    return found


def dataflow_billing(jobs: list[dict[str, Any]]) -> list[Billable]:
    active = {"JOB_STATE_RUNNING", "JOB_STATE_DRAINING", "JOB_STATE_PENDING", "JOB_STATE_QUEUED"}
    return [
        Billable("dataflow", str(j.get("name") or j.get("id")), "streaming job is active", 0.25)
        for j in jobs
        if j.get("currentState") in active or j.get("state") in {"Running", "Draining"}
    ]


def run_billing(services: list[dict[str, Any]]) -> list[Billable]:
    found = []
    for svc in services:
        annotations = (svc.get("spec") or {}).get("template", {}).get("metadata", {}).get("annotations", {})
        min_scale = int(annotations.get("autoscaling.knative.dev/minScale", "0"))
        if min_scale > 0 and (svc.get("metadata") or {}).get("labels", {}).get("app") == "parlevel":
            found.append(
                Billable(
                    "cloud_run",
                    svc["metadata"]["name"],
                    f"{min_scale} minimum instance(s)",
                    0.07 * min_scale,
                )
            )
    return found


def spanner_billing(instances: list[dict[str, Any]]) -> list[Billable]:
    return [
        Billable("spanner", str(i.get("name")), "provisioned instance, not the free trial", 0.9)
        for i in instances
        if i.get("labels", {}).get("app") == "parlevel" and i.get("instanceType") != "FREE_INSTANCE"
    ]


def alloydb_billing(clusters: list[dict[str, Any]]) -> list[Billable]:
    return [
        Billable("alloydb", str(c.get("name")), "standard cluster, not the trial", 1.2)
        for c in clusters
        if c.get("labels", {}).get("app") == "parlevel" and c.get("subscriptionType") != "TRIAL"
    ]


def compute_billing(instances: list[dict[str, Any]]) -> list[Billable]:
    return [
        Billable("compute", str(i.get("name")), "virtual machine is running", 0.05)
        for i in instances
        if i.get("status") == "RUNNING"
    ]


def collect() -> list[Billable]:
    region = settings().region
    found: list[Billable] = []
    found += endpoints_billing(_gcloud_json(["ai", "endpoints", "list", f"--region={region}"]))
    found += dataflow_billing(
        _gcloud_json(["dataflow", "jobs", "list", f"--region={region}", "--status=active"])
    )
    found += run_billing(_gcloud_json(["run", "services", "list", f"--region={region}"]))
    found += spanner_billing(_gcloud_json(["spanner", "instances", "list"]))
    found += alloydb_billing(_gcloud_json(["alloydb", "clusters", "list", f"--region={region}"]))
    found += compute_billing(_gcloud_json(["compute", "instances", "list"]))
    return found


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--table", action="store_true")
    parser.add_argument("--fail-if-any", action="store_true")
    args = parser.parse_args(argv)
    found = collect()
    if args.table:
        if not found:
            print("nothing billable is up")
        for item in found:
            print(f"{item.kind:10} {item.name:50} {item.reason} (about {item.approx_usd_per_hour} USD/h)")
        total = sum(i.approx_usd_per_hour for i in found)
        print(f"total about {total:.2f} USD per hour")
    else:
        print(json.dumps([asdict(i) for i in found], indent=2))
    return 1 if (args.fail_if_any and found) else 0


if __name__ == "__main__":
    sys.exit(main())
