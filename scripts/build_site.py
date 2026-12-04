"""Render site/index.html from the evidence ledger. The page claims only what the ledger holds."""

from __future__ import annotations

import html
from pathlib import Path

from parlevel import evidence

ROOT = evidence.ROOT
FIRST_LINE = (
    "A personal project. Built in December 2026 on my own Google Cloud project, with public data. "
    "No employer data, code or name is used here."
)
ARCHITECTURE = """flowchart LR
  P[Planner] --> R[Agent Runtime: coordinator]
  R --> D[demand analyst] & S[stock and orders] & PO[policy] & O[order drafter]
  D & S & PO & O --> TR[toolbox-read on Cloud Run]
  O --> TW[toolbox-write on Cloud Run: drafts only]
  TR --> BQ[(BigQuery: orders, features, vector search)]
  TR --> SP[(Spanner: stock, orders, risk, approvals)]
  TW --> SP
  R --> V{verifier in code}
  V -->|draft| A[planner approves] --> SP
  BQ --> M[training job and pipeline] --> E[online endpoint]
  E -.-> DF[Dataflow with RunInference] -.-> SP
"""
SKILLS = [
    (
        "Agents that automate a business workflow on the managed runtime",
        "parlevel/agents/build.py",
        "agent_runtime",
    ),
    ("Multi agent systems with the Agent Development Kit", "parlevel/agents/build.py", "multi_agent"),
    (
        "MCP Toolbox connecting agents to BigQuery and Spanner securely",
        "parlevel/tools/tools.yaml",
        "toolbox_cloud_run",
    ),
    ("Model training, tuning and deployment on BigQuery features", "parlevel/model/", "managed_training"),
    ("Streaming on Dataflow with RunInference against an endpoint", "parlevel/stream/", "stream_proof"),
    (
        "Grounding with vector search in BigQuery and in AlloyDB",
        "parlevel/data/grounding.py",
        "vector_search_bq",
    ),
    ("Model Garden, pipelines and model evaluation", "parlevel/evals/", "golden_eval"),
    (
        "Advanced SQL, Python, scaling, encoding and imputation",
        "parlevel/data/sql/, parlevel/model/core.py",
        "features_no_leak",
    ),
    ("Cloud Storage and online endpoints", "parlevel/model/endpoint.py", "parity_test"),
    ("Stateful real time processing", "parlevel/stream/", "stream_proof"),
    ("Status notes, asking for help early, a consultative approach", "engagement/", None),
    ("What moves to AWS or Azure, and what changes", "engagement/12-portability.md", None),
]


def table(rows: list[list[str]], head: list[str]) -> str:
    cells = "".join(f"<th>{html.escape(h)}</th>" for h in head)
    body = "".join("<tr>" + "".join(f"<td>{c}</td>" for c in r) + "</tr>" for r in rows)
    return f"<table><thead><tr>{cells}</tr></thead><tbody>{body}</tbody></table>"


def main() -> None:
    ledger = evidence.load()
    repo = "https://github.com/mekala27-45/parlevel/blob/main/"
    ev_rows = []
    for e in ledger.entries.values():
        nums = ", ".join(f"{k} {v}" for k, v in e.numbers.items()) or "-"
        link = f'<a href="{repo}{e.raw}">{html.escape(Path(e.raw).name)}</a>' if e.raw else "-"
        ev_rows.append(
            [
                html.escape(e.capability),
                evidence.STATUS_LABEL[e.status],
                e.date or "-",
                html.escape(nums),
                link,
            ]
        )
    skill_rows = []
    for name, path, key in SKILLS:
        entry = ledger.entries.get(key) if key else None
        status = evidence.STATUS_LABEL[entry.status] if entry else "documents"
        skill_rows.append(
            [html.escape(name), f'<a href="{repo}{path.split(",")[0]}">{html.escape(path)}</a>', status]
        )
    not_built = [html.escape(e.capability) for e in ledger.entries.values() if e.status == "not_built"]
    page = f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Parlevel</title>
<style>
body{{font:16px/1.5 system-ui,sans-serif;max-width:980px;margin:2rem auto;padding:0 1rem;color:#1d2433}}
.note{{background:#f3f6fb;border-left:4px solid #3b6fb6;padding:.75rem 1rem}}
table{{border-collapse:collapse;width:100%;font-size:14px;margin:1rem 0}}
th,td{{border:1px solid #d5dbe6;padding:.4rem .5rem;text-align:left;vertical-align:top}}
th{{background:#eef2f8}} code{{background:#f1f3f6;padding:0 .2rem}}
</style>
<script type="module">import mermaid from "https://cdn.jsdelivr.net/npm/mermaid@11/dist/mermaid.esm.min.mjs";mermaid.initialize({{startOnLoad:true}});</script>
</head><body>
<p class="note">{FIRST_LINE}</p>
<h1>Parlevel</h1>
<p>A replenishment planning assistant for Cedar Fork Wholesale, a fictional beverage distributor. A planner asks
what will run short and why, and gets answers with cited numbers and cited policy. Draft purchase orders wait
for a human yes. Order history is the public Iowa liquor sales table; stock and vendor terms are simulated.</p>
<p><a href="https://github.com/mekala27-45/parlevel">Code on GitHub</a>. Demo video: to be recorded.</p>
<h2>Architecture</h2>
<pre class="mermaid">{html.escape(ARCHITECTURE)}</pre>
<h2>Evidence</h2>
<p>Every row comes from evidence/ledger.yaml. A built row links to the raw output of a real run.</p>
{table(ev_rows, ["Capability", "Status", "Date", "Key numbers", "Evidence"])}
<h2>Skills map</h2>
{table(skill_rows, ["Capability", "Code", "Status"])}
<h2>Cost</h2>
<p>See <a href="{repo}engagement/09-cost.md">engagement/09-cost.md</a>, taken from the real bill.</p>
<h2>Not built</h2>
<ul>{"".join(f"<li>{n}</li>" for n in not_built) or "<li>Nothing.</li>"}</ul>
</body></html>
"""
    (ROOT / "site").mkdir(exist_ok=True)
    (ROOT / "site" / "index.html").write_text(page, encoding="utf-8")


if __name__ == "__main__":
    main()
