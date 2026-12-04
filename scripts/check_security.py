"""Security rules that must hold in every commit.

1. No service account key file, private key or API key in the repository.
2. The Toolbox tools file holds no tool that runs free form SQL.
3. Only the order drafter's tool set holds a write tool, and it has exactly one.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
TOOLS_FILE = ROOT / "parlevel" / "tools" / "tools.yaml"
WRITE_TOOLS_FILE = ROOT / "parlevel" / "tools" / "tools-write.yaml"

# Toolbox tool types that accept SQL or a question from the caller.
FREE_FORM_TYPES = re.compile(
    r"(execute-sql|execute_sql|-ask-data|-nl2sql|alloydb-ai-nl|conversational-analytics|"
    r"list-tables|get-table-info|forecast|analyze-contribution|search-catalog)",
)
KEY_PATTERNS = {
    "private key block": re.compile(r"-----BEGIN (RSA |EC )?PRIVATE KEY-----"),
    "service account key": re.compile(r'"type"\s*:\s*"service_account"'),
    "google api key": re.compile(r"AIza[0-9A-Za-z_\-]{35}"),
}
SKIP = {".venv", ".git", "node_modules"}
WRITE_TOOLS = {"create_draft_order"}


def scan_keys(root: Path = ROOT) -> list[str]:
    found: list[str] = []
    for path in root.rglob("*"):
        if not path.is_file() or SKIP.intersection(path.parts) or path.stat().st_size > 2_000_000:
            continue
        if path.name == "check_security.py":
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        for label, pattern in KEY_PATTERNS.items():
            if pattern.search(text):
                found.append(f"{path.relative_to(root)}: {label}")
    return found


def load_tools(path: Path = TOOLS_FILE) -> list[dict[str, object]]:
    if not path.exists():
        return []
    return [d for d in yaml.safe_load_all(path.read_text(encoding="utf-8")) if d]


def scan_tools(docs: list[dict[str, object]]) -> list[str]:
    found: list[str] = []
    tools = {str(d["name"]): d for d in docs if d.get("kind") == "tool"}
    for name, tool in tools.items():
        if FREE_FORM_TYPES.search(str(tool.get("type", ""))):
            found.append(f"tool {name}: type {tool.get('type')} runs free form queries")
        if tool.get("templateParameters"):
            found.append(f"tool {name}: template parameters can change the SQL text")
    for doc in docs:
        if doc.get("kind") not in {"toolset", "group"}:
            continue
        raw_members = doc.get("tools") or []
        members = {str(m) for m in raw_members} if isinstance(raw_members, list) else set()
        writes = members & WRITE_TOOLS
        if writes and doc.get("name") != "order_drafter":
            found.append(f"toolset {doc.get('name')}: holds write tool {sorted(writes)}")
    return found


def main() -> int:
    read_docs = load_tools(TOOLS_FILE)
    problems = scan_keys() + scan_tools(read_docs) + scan_tools(load_tools(WRITE_TOOLS_FILE))
    writes_in_read = [str(d["name"]) for d in read_docs if d.get("name") in WRITE_TOOLS]
    problems += [f"read service holds write tool {n}" for n in writes_in_read]
    for line in problems:
        print(line)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
