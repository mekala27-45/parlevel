"""Bootstrap check, run from a workflow: proves keyless sign in and records what exists."""

from __future__ import annotations

import os
import shutil
import subprocess
from typing import Any

from parlevel import evidence
from parlevel.config import settings


def _gcloud(*args: str) -> str:
    gcloud = shutil.which("gcloud") or "gcloud"
    out = subprocess.run([gcloud, *args], capture_output=True, text=True, check=False)  # noqa: S603
    return (out.stdout or out.stderr).strip()


def main() -> None:
    cfg = settings()
    accounts = [
        "parlevel-deployer",
        "parlevel-toolbox-read",
        "parlevel-bq-reader",
        "parlevel-toolbox-write",
        "parlevel-agent",
        "parlevel-pipeline",
        "parlevel-dataflow",
    ]
    user_keys: dict[str, Any] = {}
    for name in accounts:
        email = f"{name}@{cfg.project_id}.iam.gserviceaccount.com"
        user_keys[name] = _gcloud(
            "iam",
            "service-accounts",
            "keys",
            "list",
            f"--iam-account={email}",
            "--managed-by=user",
            "--format=value(name)",
        )
    billing = _gcloud("billing", "projects", "describe", cfg.project_id, "--format=value(billingAccountName)")
    budgets = _gcloud(
        "billing",
        "budgets",
        "list",
        f"--billing-account={billing.split('/')[-1]}",
        "--format=json(displayName,amount,thresholdRules,budgetFilter.projects)",
    )
    payload = {
        "signed_in_as": _gcloud("auth", "list", "--filter=status:ACTIVE", "--format=value(account)"),
        "credential_type": "external_account (workload identity federation)"
        if os.environ.get("GOOGLE_GHA_CREDS_PATH")
        else "unknown",
        "project": cfg.project_id,
        "user_managed_keys_per_account": user_keys,
        "budgets": budgets,
        "enabled_services": _gcloud(
            "services", "list", "--enabled", "--format=value(config.name)"
        ).splitlines(),
    }
    errors = {k: v for k, v in user_keys.items() if v.startswith("ERROR")}
    if errors:
        raise SystemExit(f"could not list keys, fix the deployer role first: {sorted(errors)}")
    no_keys = all(not v for v in user_keys.values())
    print(f"signed in as {payload['signed_in_as']}; user managed keys: {'none' if no_keys else user_keys}")
    print(f"budgets: {budgets}")
    evidence.record(
        "keyless_bootstrap",
        status="ran_on_gcp",
        raw_name="bootstrap-check.json",
        raw_payload=payload,
        numbers={
            "user_managed_keys": 0 if no_keys else sum(bool(v) for v in user_keys.values()),
            "service_accounts": len(accounts),
        },
        resources=[f"projects/{cfg.project_id}"],
        workflow_run=os.environ.get("PARLEVEL_WORKFLOW_RUN"),
    )
    if not no_keys:
        raise SystemExit("a user managed key exists; delete it")


if __name__ == "__main__":
    main()
