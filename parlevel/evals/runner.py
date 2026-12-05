"""Run the golden set against the deployed agent, or replay the last recording with no cloud call.

python -m parlevel.evals.runner --live                 all 60 questions, multi agent
python -m parlevel.evals.runner --live --compare-single  dev questions, multi and single agent
python -m parlevel.evals.runner --replay               the regression gate used in CI
"""

from __future__ import annotations

import argparse
import asyncio
import datetime as dt
import json
import os
import sys
from pathlib import Path
from typing import Any

import yaml

from parlevel import evidence
from parlevel.agents import run_state, verifier
from parlevel.evals import score

HERE = Path(__file__).resolve().parent
GOLDEN = HERE / "golden.yaml"
RECORDINGS = evidence.ROOT / "evidence" / "recordings"
LATEST = RECORDINGS / "golden-latest.json"


def load_golden() -> dict[str, Any]:
    return dict(yaml.safe_load(GOLDEN.read_text(encoding="utf-8")))


# Agent Runtime limits query requests per minute per region for this project. A question that
# hits the limit waits and starts again in a new session; it is not scored until it has run.
RETRY_WAITS = (20, 40, 60, 90, 120)


async def ask_with_retry(question: str, mode: str = "multi", model_id: str = "") -> dict[str, Any]:
    from scripts.ask import run

    for wait in (*RETRY_WAITS, None):
        try:
            out = await run(question, "pl-01", mode=mode, model_id=model_id)
            return out
        except Exception as exc:  # noqa: BLE001  scored as wrong if it never runs
            text = str(exc)
            if wait is not None and ("429" in text or "RESOURCE_EXHAUSTED" in text):
                await asyncio.sleep(wait)
                continue
            return {
                "question": question,
                "error": text[:500],
                "calls": [],
                "responses": [],
                "messages": [],
                "state": {},
            }
    raise AssertionError("unreachable")


async def run_live(questions: list[dict[str, Any]], mode: str, concurrency: int = 2) -> list[dict[str, Any]]:
    """Each question gets its own session, two at a time."""
    gate = asyncio.Semaphore(concurrency)

    async def one(entry: dict[str, Any]) -> dict[str, Any]:
        async with gate:
            out = await ask_with_retry(entry["question"], mode=mode)
        out["id"] = entry["id"]
        out["mode"] = mode
        ok = score.score(entry, out)
        print(
            f"{entry['id']:>12} {mode:6} {'PASS' if ok.correct else 'FAIL'} {ok.seconds:5.1f}s {ok.reason[:90]}",
            flush=True,
        )
        return out

    return list(await asyncio.gather(*(one(q) for q in questions)))


def evaluate(
    questions: list[dict[str, Any]], runs: list[dict[str, Any]]
) -> tuple[list[score.Score], dict[str, Any]]:
    by_id = {r["id"]: r for r in runs}
    scores = [score.score(q, by_id[q["id"]]) for q in questions if q["id"] in by_id]
    return scores, score.summarize(scores)


def replay(path: Path = LATEST) -> dict[str, Any]:
    """Re-run the verifier and the scorer over recorded tool results and answers."""
    recording = json.loads(path.read_text(encoding="utf-8"))
    golden = {q["id"]: q for q in load_golden()["questions"]}
    changed = []
    for run in recording["runs"]:
        ledger = run_state.RunLedger(planner_id="pl-01", as_of=recording.get("as_of", ""))
        for resp in run.get("responses", []):
            ledger.record(str(resp.get("name")), {}, resp.get("response"), agent=str(resp.get("agent")))
        state = run.get("state") or {}
        recorded_ok = (state.get("verdict") or {}).get("ok")
        if recorded_ok and state.get("final"):
            answer = str(state["final"]).split("\n\nNote: a retrieved passage")[0]
            verdict = asyncio.run(verifier.verify(answer, ledger, run.get("question", "")))
            if not verdict.ok:
                changed.append({"id": run["id"], "problems": verdict.problems})
    scores, summary = evaluate(
        [golden[r["id"]] for r in recording["runs"] if r["id"] in golden], recording["runs"]
    )
    return {
        "recorded_accuracy": recording["summary"]["all"]["accuracy"],
        "replayed_accuracy": summary["all"]["accuracy"],
        "verifier_changes": changed,
        "questions": len(scores),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--replay", action="store_true")
    parser.add_argument("--compare-single", action="store_true")
    parser.add_argument("--split", default="all", choices=["all", "dev", "held_out"])
    args = parser.parse_args(argv)
    if args.replay:
        result = replay()
        print(json.dumps(result, indent=2))
        drop = result["replayed_accuracy"] < result["recorded_accuracy"] or result["verifier_changes"]
        return 1 if drop else 0
    golden = load_golden()
    questions = [q for q in golden["questions"] if args.split == "all" or q["split"] == args.split]
    stamp = dt.datetime.now(dt.UTC).strftime("%Y%m%dT%H%M")
    RECORDINGS.mkdir(parents=True, exist_ok=True)
    if args.compare_single:
        dev = [q for q in golden["questions"] if q["split"] == "dev"]
        multi = asyncio.run(run_live(dev, "multi"))
        single = asyncio.run(run_live(dev, "single"))
        table = {"multi": evaluate(dev, multi)[1], "single": evaluate(dev, single)[1]}
        print(json.dumps(table, indent=2))
        evidence.record(
            "single_vs_multi",
            status="ran_on_gcp",
            raw_name=f"single-vs-multi-{stamp}.json",
            raw_payload={"table": table, "multi_runs": multi, "single_runs": single},
            numbers={
                "multi_accuracy": table["multi"]["all"]["accuracy"],
                "single_accuracy": table["single"]["all"]["accuracy"],
                "multi_mean_tokens": table["multi"]["all"]["mean_tokens"],
                "single_mean_tokens": table["single"]["all"]["mean_tokens"],
            },
            workflow_run=os.environ.get("PARLEVEL_WORKFLOW_RUN"),
        )
        return 0
    runs = asyncio.run(run_live(questions, "multi"))
    scores, summary = evaluate(questions, runs)
    recording = {"as_of": golden.get("as_of"), "taken": stamp, "summary": summary, "runs": runs}
    LATEST.write_text(json.dumps(recording, indent=2, default=str), "utf-8")
    (RECORDINGS / f"golden-{stamp}.json").write_text(json.dumps(recording, indent=2, default=str), "utf-8")
    print(json.dumps(summary, indent=2))
    evidence.record(
        "golden_eval",
        status="ran_on_gcp",
        raw_name=f"golden-eval-{stamp}.json",
        raw_payload={"summary": summary, "scores": json.loads(score.dumps(scores))},
        numbers={
            "questions": summary["all"]["n"],
            "accuracy": summary["all"]["accuracy"],
            "held_out_accuracy": summary["held_out"].get("accuracy"),
            "median_seconds": summary["all"]["median_seconds"],
            "cost_usd_per_question": summary["all"]["cost_usd_per_question"],
        },
        workflow_run=os.environ.get("PARLEVEL_WORKFLOW_RUN"),
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
