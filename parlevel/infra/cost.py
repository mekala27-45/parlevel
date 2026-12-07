"""Cost report: the bill as read, next to what the evidence files measured.

python -m parlevel.infra.cost

The bill comes from evidence/bill-readings.yaml, typed in by hand from Billing, Reports, because the
billing API does not return costs and no billing export to BigQuery was set up. The measured side
is model tokens from the golden runs and the experiments, priced at the regional list price, plus
the machine time each run recorded. Nothing here is a bill until a reading says so.
"""

from __future__ import annotations

import datetime as dt
import glob
import json
import sys
from pathlib import Path
from typing import Any

import yaml

from parlevel import evidence

ROOT = Path(__file__).resolve().parent.parent.parent
RUNS = ROOT / "evidence" / "runs"


def model_tokens() -> dict[str, Any]:
    """Agent token cost per run file, as the scorer priced it (regional list price, upper bound)."""
    out: dict[str, float] = {}
    for path in sorted(glob.glob(str(RUNS / "golden-eval-*.json"))):
        data = json.loads(Path(path).read_text("utf-8"))
        out[Path(path).name] = round(sum(s.get("cost_usd", 0.0) for s in data["scores"]), 4)
    for path in sorted(glob.glob(str(RUNS / "model-comparison-*.json"))):
        data = json.loads(Path(path).read_text("utf-8"))
        prices = data["prices_per_million"]
        for label, runs in data["runs"].items():
            model = label.split(" ")[0]
            if label.startswith("gemini-3.8-flash"):
                continue  # these rows are the golden run, counted above
            cost = sum(
                ((r.get("state") or {}).get("usage") or {}).get("prompt_tokens", 0)
                * prices[model]["input"]
                / 1e6
                + ((r.get("state") or {}).get("usage") or {}).get("output_tokens", 0)
                * prices[model]["output"]
                / 1e6
                for r in runs
            )
            out[f"{Path(path).name} {label}"] = round(cost, 4)
    for path in sorted(glob.glob(str(RUNS / "single-vs-multi-*.json"))):
        data = json.loads(Path(path).read_text("utf-8"))
        single = data["table"]["single"]
        out[f"{Path(path).name} single"] = round(single["cost_usd_per_question"] * single["n"], 4)
    return {"by_run": out, "total_usd": round(sum(out.values()), 2)}


def machine_time() -> list[dict[str, Any]]:
    """What ran on machines, from the run files. Durations as recorded; no price applied."""
    rows: list[dict[str, Any]] = []

    def read(name: str) -> dict[str, Any] | None:
        path = RUNS / name
        return json.loads(path.read_text("utf-8")) if path.exists() else None

    training = read("training-job.json")
    if training:
        rows.append(
            {
                "what": "training job, n1-standard-4",
                "minutes": training.get("minutes"),
                "file": "training-job.json",
            }
        )
    tuning = read("tuning-job.json")
    if tuning:
        rows.append(
            {
                "what": "tuning job, 8 trials, 2 at a time",
                "minutes": tuning.get("minutes"),
                "file": "tuning-job.json",
            }
        )
    for path in sorted(glob.glob(str(RUNS / "pipeline-run-*.json"))):
        data = json.loads(Path(path).read_text("utf-8"))
        rows.append({"what": "pipeline run", "minutes": data.get("minutes"), "file": Path(path).name})
    for path in sorted(glob.glob(str(RUNS / "stream-proof-*.json"))):
        data = json.loads(Path(path).read_text("utf-8"))
        rows.append(
            {
                "what": "Dataflow job, one n1-standard-2 worker",
                "job": data.get("job"),
                "final_state": data.get("final_state"),
                "file": Path(path).name,
            }
        )
    return rows


def main() -> int:
    readings = yaml.safe_load((ROOT / "evidence" / "bill-readings.yaml").read_text("utf-8"))["readings"]
    tokens = model_tokens()
    report = {
        "made_at": dt.datetime.now(dt.UTC).isoformat(),
        "bill_readings": readings,
        "measured_model_tokens": tokens,
        "machine_time": machine_time(),
        "budget_usd": 30,
        "note": "The bill reading is the source of truth. The measured token figure covers agent calls only, so "
        "it is lower than the Vertex AI line on the bill, which also holds jobs, the endpoint, Agent Runtime "
        "compute, embeddings and the verifier's model checks.",
    }
    print(json.dumps(report, indent=2, default=str))
    last = readings[-1]
    evidence.record(
        "cost_report",
        status="ran_on_gcp",
        raw_name="cost-report.json",
        raw_payload=report,
        numbers={
            "last_bill_read_at": last["read_at"],
            "last_bill_usage_usd": last["usage_usd"],
            "last_bill_after_credits_usd": last["total_after_credits_usd"],
            "measured_agent_tokens_usd": tokens["total_usd"],
            "budget_usd": 30,
        },
        note=report["note"],
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
