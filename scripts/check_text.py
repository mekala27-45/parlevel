"""Fail when a tracked text file holds an em dash or a marketing word.

Run with: uv run python scripts/check_text.py
"""

from __future__ import annotations

import re
import shutil
import subprocess
import sys
from pathlib import Path

EM_DASH = "—"
MARKETING_WORDS = (
    "robust",
    "seamless",
    "comprehensive",
    "leverage",
    "cutting edge",
    "cutting-edge",
    "delve",
    "elevate",
    "unlock",
    "empower",
    "harness",
)
TEXT_SUFFIXES = {".py", ".md", ".sql", ".yaml", ".yml", ".sh", ".toml", ".txt", ".html", ".css"}
# Prose only: code may name a library function such as harness or leverage by accident.
PROSE_SUFFIXES = {".md", ".txt", ".html"}
SKIP_PARTS = {".venv", "node_modules", ".git"}
WORD_RE = {w: re.compile(rf"\b{re.escape(w)}\b", re.IGNORECASE) for w in MARKETING_WORDS}


def tracked_files(root: Path) -> list[Path]:
    git = shutil.which("git")
    try:
        if git is None:
            raise OSError("git not found")
        out = subprocess.run(  # noqa: S603
            [git, "ls-files", "--cached", "--others", "--exclude-standard"],
            cwd=root,
            capture_output=True,
            text=True,
            check=True,
        ).stdout
        paths = [root / line for line in out.splitlines() if line]
    except (OSError, subprocess.CalledProcessError):
        paths = [p for p in root.rglob("*") if p.is_file()]
    return [p for p in paths if not SKIP_PARTS.intersection(p.parts)]


def problems_in(path: Path, text: str) -> list[str]:
    found: list[str] = []
    for number, line in enumerate(text.splitlines(), start=1):
        if EM_DASH in line:
            found.append(f"{path}:{number}: em dash")
        if path.suffix in PROSE_SUFFIXES:
            for word, pattern in WORD_RE.items():
                if pattern.search(line):
                    found.append(f"{path}:{number}: marketing word '{word}'")
    return found


def main() -> int:
    root = Path(__file__).resolve().parent.parent
    problems: list[str] = []
    for path in tracked_files(root):
        if path.suffix not in TEXT_SUFFIXES or path.name == "check_text.py":
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, FileNotFoundError):
            continue
        problems.extend(problems_in(path.relative_to(root), text))
    for line in problems:
        print(line)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
