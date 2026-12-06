"""The evidence ledger: one entry per capability, and the tables rendered from it.

The README table and the results page are generated from evidence/ledger.yaml.
A test fails when either claims something the ledger does not hold.
"""

from __future__ import annotations

import datetime as dt
import json
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, Field, model_validator

ROOT = Path(__file__).resolve().parent.parent
LEDGER_PATH = ROOT / "evidence" / "ledger.yaml"
RUNS_DIR = ROOT / "evidence" / "runs"

Status = Literal["ran_on_gcp", "local_only", "not_built"]
STATUS_LABEL = {
    "ran_on_gcp": "ran on Google Cloud",
    "local_only": "local only",
    "not_built": "not built",
}


class Entry(BaseModel):
    capability: str
    status: Status = "not_built"
    date: str | None = None
    workflow_run: str | None = None
    resources: list[str] = Field(default_factory=list)
    numbers: dict[str, Any] = Field(default_factory=dict)
    raw: str | None = None
    note: str | None = None

    @model_validator(mode="after")
    def _built_needs_raw(self) -> Entry:
        if self.status != "not_built" and not self.raw:
            raise ValueError(f"{self.capability}: a built entry needs a raw output file")
        return self


class Ledger(BaseModel):
    entries: dict[str, Entry]

    def built(self) -> dict[str, Entry]:
        return {k: v for k, v in self.entries.items() if v.status != "not_built"}


def load(path: Path = LEDGER_PATH) -> Ledger:
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    return Ledger(entries={k: Entry(**v) for k, v in (data.get("entries") or {}).items()})


def save(ledger: Ledger, path: Path = LEDGER_PATH) -> None:
    payload = {
        "entries": {
            k: v.model_dump(exclude_none=True, exclude_defaults=False) for k, v in ledger.entries.items()
        }
    }
    header = (
        "# Evidence ledger. One entry per capability. Written by workflows from real runs.\n"
        "# status: ran_on_gcp, local_only or not_built. A built entry points at its raw file.\n"
    )
    path.write_text(header + yaml.safe_dump(payload, sort_keys=False, width=100), "utf-8")


def record(
    key: str,
    *,
    status: Status,
    raw_name: str,
    raw_payload: dict[str, Any],
    numbers: dict[str, Any] | None = None,
    resources: list[str] | None = None,
    workflow_run: str | None = None,
    note: str | None = None,
    path: Path = LEDGER_PATH,
) -> Entry:
    """Write one raw output file and point the ledger entry at it."""
    RUNS_DIR.mkdir(parents=True, exist_ok=True)
    raw_path = RUNS_DIR / raw_name
    raw_path.write_text(json.dumps(raw_payload, indent=2, default=str) + "\n", "utf-8")
    ledger = load(path)
    current = ledger.entries.get(key, Entry(capability=key))
    entry = current.model_copy(
        update={
            "status": status,
            "date": dt.date.today().isoformat(),
            "raw": f"evidence/runs/{raw_name}",
            "numbers": numbers or {},
            "resources": resources or [],
            "workflow_run": workflow_run,
            # A note belongs to the run it describes; a new run starts without the old note.
            "note": note,
        }
    )
    ledger.entries[key] = entry
    save(ledger, path)
    return entry


def _cell(value: Any) -> str:
    return str(value).replace("|", "/")


def render_table(ledger: Ledger) -> str:
    """Markdown table of every capability, used by the README and the results page."""
    lines = ["| Capability | Status | Date | Key numbers | Evidence |", "|---|---|---|---|---|"]
    for entry in ledger.entries.values():
        numbers = ", ".join(f"{k} {_cell(v)}" for k, v in entry.numbers.items()) or "-"
        raw = f"[{Path(entry.raw).name}]({entry.raw})" if entry.raw else "-"
        lines.append(
            f"| {entry.capability} | {STATUS_LABEL[entry.status]} | {entry.date or '-'} | {numbers} | {raw} |"
        )
    return "\n".join(lines)


README_START = "<!-- ledger:start -->"
README_END = "<!-- ledger:end -->"


def render_into(text: str, ledger: Ledger) -> str:
    """Replace the block between the ledger markers with a fresh table."""
    start = text.index(README_START) + len(README_START)
    end = text.index(README_END)
    return text[:start] + "\n" + render_table(ledger) + "\n" + text[end:]
