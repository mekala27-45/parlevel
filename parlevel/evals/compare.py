"""Three models on the 40 development questions, through the deployed agent.

Every model runs the same agents, tools and verifier. Only the model id changes, chosen per
session with the model_id state key. The open model from Model Garden was not tried in this
release; the third row is an older Flash-Lite tier, and the README says so.

python -m parlevel.evals.compare
"""

from __future__ import annotations

import asyncio
import datetime as dt
import json
import os
import sys
from typing import Any

from parlevel import evidence
from parlevel.config import settings
from parlevel.evals import runner, score

# Standard price per million tokens, non-global (regional) rows, read on 2026-12-05 from the
# Gemini platform pricing page. The agents call us-central1. An upper bound: cached input is
# cheaper and is not split out here.
PRICES: dict[str, dict[str, float]] = {
    "gemini-3.8-flash": {"input": 0.825, "output": 4.125},
    "gemini-3.5-flash-lite": {"input": 0.33, "output": 2.75},
    "gemini-3.1-flash-lite": {"input": 0.275, "output": 1.65},
}


async def run_model(questions: list[dict[str, Any]], model_id: str) -> list[dict[str, Any]]:
    from scripts.ask import run

    gate = asyncio.Semaphore(5)

    async def one(entry: dict[str, Any]) -> dict[str, Any]:
        async with gate:
            try:
                out = await run(entry["question"], "pl-01", model_id=model_id)
            except Exception as exc:  # noqa: BLE001  scored as wrong, the run goes on
                out = {"question": entry["question"], "error": str(exc)[:500], "calls": [], "state": {}}
        out["id"] = entry["id"]
        out["model"] = model_id
        ok = score.score(entry, out)
        print(
            f"{entry['id']:>12} {model_id:24} {'PASS' if ok.correct else 'FAIL'} {ok.seconds:5.1f}s",
            flush=True,
        )
        return out

    return list(await asyncio.gather(*(one(q) for q in questions)))


def cost_of(runs: list[dict[str, Any]], model_id: str) -> float:
    price = PRICES[model_id]
    total = 0.0
    for r in runs:
        usage = (r.get("state") or {}).get("usage") or {}
        total += int(usage.get("prompt_tokens", 0)) * price["input"] / 1e6
        total += int(usage.get("output_tokens", 0)) * price["output"] / 1e6
    return round(total / max(len(runs), 1), 5)


def main() -> int:
    golden = runner.load_golden()
    dev = [q for q in golden["questions"] if q["split"] == "dev"]
    table: dict[str, Any] = {}
    all_runs: dict[str, list[dict[str, Any]]] = {}
    for model_id in settings().model_choices:
        runs = asyncio.run(run_model(dev, model_id))
        _, summary = runner.evaluate(dev, runs)
        row = dict(summary["all"])
        row["cost_usd_per_question"] = cost_of(runs, model_id)
        row["errors"] = sum(1 for r in runs if r.get("error"))
        table[model_id] = row
        all_runs[model_id] = runs
    print(json.dumps(table, indent=2))
    stamp = dt.datetime.now(dt.UTC).strftime("%Y%m%dT%H%M")
    numbers: dict[str, Any] = {"questions": len(dev)}
    for model_id, row in table.items():
        short = model_id.replace("gemini-", "").replace(".", "_").replace("-", "_")
        numbers[f"{short}_accuracy"] = row["accuracy"]
        numbers[f"{short}_cost_usd_per_q"] = row["cost_usd_per_question"]
    evidence.record(
        "model_comparison",
        status="ran_on_gcp",
        raw_name=f"model-comparison-{stamp}.json",
        raw_payload={"table": table, "prices_per_million": PRICES, "runs": all_runs},
        numbers=numbers,
        workflow_run=os.environ.get("PARLEVEL_WORKFLOW_RUN"),
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
