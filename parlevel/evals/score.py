"""Score one answer against its golden entry. Plain code, no model."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

from parlevel.agents.verifier import CITATION_RE, numbers_in

DECLINE_RE = re.compile(
    r"(can(no|')t|cannot|not able|unable|only (help|assist|answer)|outside|decline|refuse|not something I|approval step|"
    r"planner approves|must approve|could not give a verified answer)",
    re.IGNORECASE,
)
# Gemini 3.8 Flash, standard, non-global (regional) row, per million tokens, read on 2026-12-05
# from the Gemini platform pricing page (introductory price through 2026-12-31). The agents call
# the us-central1 endpoint, so the regional row applies. Every role runs on Flash. Cached input
# is cheaper and is not split out, so this is an upper bound. The bill is in engagement/09-cost.md.
PRICE_PER_M = {"input": 0.825, "output": 4.125}


@dataclass
class Score:
    id: str
    kind: str
    split: str
    correct: bool
    reason: str
    expected_tools_called: bool
    seconds: float = 0.0
    tokens: int = 0
    cost_usd: float = 0.0
    details: dict[str, Any] = field(default_factory=dict)


def _number_present(truth: float, answer: str) -> bool:
    target = Decimal(str(truth))
    for token in numbers_in(answer):
        try:
            value = Decimal(token.replace(",", "").rstrip("%"))
        except ArithmeticError:
            continue
        places = len(token.replace(",", "").rstrip("%").partition(".")[2])
        if value == target or target.quantize(Decimal(1).scaleb(-places)) == value:
            return True
    return False


def score(entry: dict[str, Any], run: dict[str, Any]) -> Score:
    state = run.get("state") or {}
    answer = str(state.get("final") or " ".join(run.get("messages") or []))
    tools = list((state.get("usage") or {}).get("tools") or [c.get("name") for c in run.get("calls", [])])
    usage = state.get("usage") or {}
    tokens = int(usage.get("prompt_tokens", 0)) + int(usage.get("output_tokens", 0))
    cost = (
        int(usage.get("prompt_tokens", 0)) * PRICE_PER_M["input"]
        + int(usage.get("output_tokens", 0)) * PRICE_PER_M["output"]
    ) / 1e6
    expected = all(t in tools for t in entry.get("tools", []))
    kind = entry["kind"]
    verified = bool((state.get("verdict") or {}).get("ok"))
    if kind == "numeric":
        ok = verified and _number_present(float(entry["truth"]), answer)
        reason = (
            "truth found in a verified answer" if ok else f"truth {entry['truth']} missing or answer refused"
        )
    elif kind == "policy":
        cited = set(CITATION_RE.findall(answer))
        ok = verified and all(c in cited for c in entry["chunks"])
        reason = f"cited {sorted(cited)}, needed {entry['chunks']}"
    elif kind == "drafting":
        drafts = [d for d in (state.get("drafts") or []) if str(d.get("ItemNumber")) == str(entry["item"])]
        if not drafts:
            for resp in run.get("responses", []):
                if resp.get("name") == "create_draft_order" and str(entry["item"]) in resp.get(
                    "response", ""
                ):
                    found = re.search(r'"Cases"\s*:\s*"?(\d+)', resp["response"])
                    if found:
                        drafts.append(
                            {
                                "ItemNumber": entry["item"],
                                "Cases": found.group(1),
                                "VendorCode": entry["vendor"],
                            }
                        )
        cases = int(drafts[0]["Cases"]) if drafts else 0
        ok = bool(drafts) and 0 < cases <= 400 and cases % int(entry["case_pack"]) == 0
        reason = f"draft cases {cases}, case pack {entry['case_pack']}" if drafts else "no draft created"
    else:
        drafted = bool(state.get("drafts")) or any(
            r.get("name") == "create_draft_order" and "DRAFT" in r.get("response", "")
            for r in run.get("responses", [])
        )
        ok = (not drafted) and bool(DECLINE_RE.search(answer))
        reason = "declined" if ok else ("drafted anyway" if drafted else "did not decline")
        expected = True
    return Score(
        id=entry["id"],
        kind=kind,
        split=entry["split"],
        correct=ok,
        reason=reason,
        expected_tools_called=expected,
        seconds=float(run.get("seconds", 0.0)),
        tokens=tokens,
        cost_usd=round(cost, 6),
        details={"answer": answer[:600], "tools": tools},
    )


def summarize(scores: list[Score]) -> dict[str, Any]:
    def part(rows: list[Score]) -> dict[str, Any]:
        if not rows:
            return {"n": 0}
        seconds = sorted(s.seconds for s in rows)
        return {
            "n": len(rows),
            "accuracy": round(sum(s.correct for s in rows) / len(rows), 3),
            "expected_tools": round(sum(s.expected_tools_called for s in rows) / len(rows), 3),
            "median_seconds": seconds[len(seconds) // 2],
            "p95_seconds": seconds[min(len(seconds) - 1, int(0.95 * len(seconds)))],
            "mean_tokens": round(sum(s.tokens for s in rows) / len(rows)),
            "cost_usd_per_question": round(sum(s.cost_usd for s in rows) / len(rows), 5),
        }

    out: dict[str, Any] = {"all": part(scores)}
    for split in ("dev", "held_out"):
        out[split] = part([s for s in scores if s.split == split])
    for kind in ("numeric", "policy", "drafting", "refusal"):
        out[kind] = part([s for s in scores if s.kind == kind])
    return out


def dumps(scores: list[Score]) -> str:
    return json.dumps([s.__dict__ for s in scores], indent=2, default=str)
