"""Three models, and single against multi agent, on the 40 development questions.

Every run goes through the deployed agent with the same tools and verifier. The model is chosen
per session with the model_id state key, the single agent with the mode key. The open model from
Model Garden was not tried in this release; the third row is an older Flash-Lite tier.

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


async def run_model(
    questions: list[dict[str, Any]], model_id: str, mode: str = "multi"
) -> list[dict[str, Any]]:
    gate = asyncio.Semaphore(2)

    async def one(entry: dict[str, Any]) -> dict[str, Any]:
        async with gate:
            out = await runner.ask_with_retry(entry["question"], mode=mode, model_id=model_id)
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
    return run(only_single="--single" in sys.argv[1:])


def run(only_single: bool = False) -> int:
    """Flash with the multi agent design comes from the latest golden run (its 40 development
    questions, same deployment, same day). The other three rows run here."""
    golden = runner.load_golden()
    dev = [q for q in golden["questions"] if q["split"] == "dev"]
    dev_ids = {q["id"] for q in dev}
    recording = json.loads(runner.LATEST.read_text(encoding="utf-8"))
    flash = settings().model_flash
    runs: dict[str, list[dict[str, Any]]] = {
        f"{flash} multi": [r for r in recording["runs"] if r["id"] in dev_ids],
    }
    runs[f"{flash} single"] = asyncio.run(run_model(dev, flash, mode="single"))
    if only_single:
        record_single(dev, runs, recording)
        return 0
    for model_id in settings().model_choices:
        if model_id != flash:
            runs[f"{model_id} multi"] = asyncio.run(run_model(dev, model_id))
    table: dict[str, Any] = {}
    for label, rows in runs.items():
        model_id = label.split(" ")[0]
        _, summary = runner.evaluate(dev, rows)
        row = dict(summary["all"])
        row["cost_usd_per_question"] = cost_of(rows, model_id)
        row["errors"] = sum(1 for r in rows if r.get("error"))
        table[label] = row
    print(json.dumps(table, indent=2))
    stamp = dt.datetime.now(dt.UTC).strftime("%Y%m%dT%H%M")
    workflow = os.environ.get("PARLEVEL_WORKFLOW_RUN")
    source = f"flash multi rows from {runner.LATEST.name} taken {recording.get('taken')}"
    models = {k: v for k, v in table.items() if k.endswith(" multi")}
    numbers: dict[str, Any] = {"questions": len(dev)}
    for label, row in models.items():
        short = label.split(" ")[0].replace("gemini-", "").replace(".", "_").replace("-", "_")
        numbers[f"{short}_accuracy"] = row["accuracy"]
        numbers[f"{short}_cost_usd_per_q"] = row["cost_usd_per_question"]
    evidence.record(
        "model_comparison",
        status="ran_on_gcp",
        raw_name=f"model-comparison-{stamp}.json",
        raw_payload={
            "table": models,
            "prices_per_million": PRICES,
            "source": source,
            "runs": {k: v for k, v in runs.items() if k.endswith(" multi")},
        },
        numbers=numbers,
        workflow_run=workflow,
        note="Three Gemini tiers. The open model from Model Garden was not tried in this release.",
    )
    record_single(dev, runs, recording)
    return 0


def record_single(
    dev: list[dict[str, Any]], runs: dict[str, list[dict[str, Any]]], recording: dict[str, Any]
) -> None:
    flash = settings().model_flash
    stamp = dt.datetime.now(dt.UTC).strftime("%Y%m%dT%H%M")
    table = {}
    for label in (f"{flash} multi", f"{flash} single"):
        _, summary = runner.evaluate(dev, runs[label])
        table[label] = dict(summary["all"], cost_usd_per_question=cost_of(runs[label], flash))
    multi, single = table[f"{flash} multi"], table[f"{flash} single"]
    drafting = {q["id"] for q in dev if q["kind"] == "drafting"}
    reads = [q for q in dev if q["id"] not in drafting]
    read_scores = {
        label: runner.evaluate(reads, [r for r in runs[label] if r["id"] not in drafting])[1]["all"][
            "accuracy"
        ]
        for label in table
    }
    evidence.record(
        "single_vs_multi",
        status="ran_on_gcp",
        raw_name=f"single-vs-multi-{stamp}.json",
        raw_payload={
            "table": {"multi": multi, "single": single},
            "read_questions_accuracy": read_scores,
            "source": f"multi rows from {runner.LATEST.name} taken {recording.get('taken')}",
            "single_runs": runs[f"{flash} single"],
        },
        numbers={
            "questions": len(dev),
            "multi_accuracy": multi["accuracy"],
            "single_accuracy": single["accuracy"],
            "multi_median_seconds": multi["median_seconds"],
            "single_median_seconds": single["median_seconds"],
            "multi_mean_tokens": multi["mean_tokens"],
            "single_mean_tokens": single["mean_tokens"],
        },
        workflow_run=os.environ.get("PARLEVEL_WORKFLOW_RUN"),
    )


if __name__ == "__main__":
    sys.exit(main())
