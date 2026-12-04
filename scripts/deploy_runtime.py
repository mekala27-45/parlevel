"""Deploy the agents to Agent Runtime with the ADK command line, and record the result.

Stages a folder with agent.py, the parlevel package, requirements and a .env of non secret
settings, then runs `adk deploy agent_engine` with the runtime's own service account,
tracing on, and zero minimum instances so an idle runtime costs nothing.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

from parlevel import evidence
from parlevel.config import settings
from parlevel.data import bq
from parlevel.data.toolbox_check import service_url

ROOT = Path(__file__).resolve().parent.parent
REQUIREMENTS = """google-adk[toolbox]==2.16.0
google-cloud-agentplatform[agent-engines]>=2.11,<3
google-genai>=2.34,<4
google-cloud-spanner>=3.72,<4
google-cloud-bigquery>=3.47,<4
pydantic>=2.12,<3
pyyaml>=6.0.2,<7
"""
AGENT_PY = '''"""Agent Runtime entry point for Parlevel."""

import os
import sys

# The parlevel package is staged inside this folder; make it importable by its own name.
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from parlevel.agents.app import root_agent  # noqa: E402

__all__ = ["root_agent"]
'''


def stage(folder: Path, env: dict[str, str]) -> None:
    folder.mkdir(parents=True)
    (folder / "__init__.py").write_text("from . import agent  # noqa: F401\n", "utf-8")
    (folder / "agent.py").write_text(AGENT_PY, "utf-8")
    (folder / "requirements.txt").write_text(REQUIREMENTS, "utf-8")
    (folder / ".env").write_text("".join(f"{k}={v}\n" for k, v in env.items()), "utf-8")
    shutil.copytree(
        ROOT / "parlevel", folder / "parlevel", ignore=shutil.ignore_patterns("__pycache__", "*.pyc")
    )


def main() -> None:
    cfg = settings()
    env = {
        "PARLEVEL_PROJECT": cfg.project_id,
        "PARLEVEL_REGION": cfg.region,
        "PARLEVEL_SPANNER_INSTANCE": cfg.spanner_instance,
        "PARLEVEL_SPANNER_DATABASE": cfg.spanner_database,
        "PARLEVEL_MODEL_FLASH": cfg.model_flash,
        "PARLEVEL_MODEL_LITE": cfg.model_lite,
        "PARLEVEL_TOOLBOX_READ_URL": service_url("toolbox-read"),
        "PARLEVEL_TOOLBOX_WRITE_URL": service_url("toolbox-write"),
        "PARLEVEL_AS_OF": bq.as_of_date().isoformat(),
        "GOOGLE_GENAI_USE_VERTEXAI": "TRUE",
        "GOOGLE_CLOUD_LOCATION": "global",
        "GOOGLE_CLOUD_AGENT_ENGINE_ENABLE_TELEMETRY": "true",
        "ADK_CAPTURE_MESSAGE_CONTENT_IN_SPANS": "false",
    }
    config = {"min_instances": 0, "max_instances": 1, "labels": {"app": "parlevel"}}
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp) / "parlevel_agent"
        stage(folder, env)
        config_path = Path(tmp) / "agent_engine_config.json"
        config_path.write_text(json.dumps(config), "utf-8")
        adk = shutil.which("adk") or "adk"
        started = time.monotonic()
        out = subprocess.run(  # noqa: S603
            [
                adk,
                "deploy",
                "agent_engine",
                f"--project={cfg.project_id}",
                f"--region={cfg.region}",
                "--display_name=parlevel",
                "--description=Parlevel replenishment planning assistant (personal project)",
                f"--service_account=parlevel-agent@{cfg.project_id}.iam.gserviceaccount.com",
                "--trace_to_cloud",
                "--otel_to_cloud",
                "--update_if_exists",
                f"--agent_engine_config_file={config_path}",
                str(folder),
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        seconds = round(time.monotonic() - started)
    print(out.stdout[-4000:])
    print(out.stderr[-4000:])
    match = re.search(r"projects/[^/\s]+/locations/[^/\s]+/reasoningEngines/\d+", out.stdout + out.stderr)
    if out.returncode != 0 or not match:
        raise SystemExit(f"deploy failed with exit code {out.returncode}")
    resource = match.group(0)
    Path(ROOT / "infra" / "runtime.env").write_text(f"PARLEVEL_RUNTIME={resource}\n", "utf-8")
    evidence.record(
        "agent_runtime",
        status="ran_on_gcp",
        raw_name="agent-runtime-deploy.json",
        raw_payload={
            "resource": resource,
            "deploy_seconds": seconds,
            "config": config,
            "env_keys": sorted(env),
            "stdout_tail": out.stdout[-2000:],
        },
        numbers={"deploy_seconds": seconds, "min_instances": 0},
        resources=[resource],
        workflow_run=os.environ.get("PARLEVEL_WORKFLOW_RUN"),
    )


if __name__ == "__main__":
    main()
