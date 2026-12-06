"""Bring evidence from ops/* branches into the working tree.

Each ops workflow run pushes a branch with its raw output files and its ledger entries.
Merging those branches one by one conflicts on the ledger, so this copies the run files and
takes only the ledger entries each run wrote, found by the run id in their workflow_run link.
Give branches oldest run first.

usage: python scripts/merge_evidence.py origin/ops/curate-123 [origin/ops/other-456 ...]
"""

from __future__ import annotations

import shutil
import subprocess
import sys

import yaml

from parlevel import evidence

GIT = shutil.which("git") or "git"


def git(*args: str) -> str:
    return subprocess.run([GIT, *args], capture_output=True, text=True, check=True).stdout  # noqa: S603


def merge(branch: str) -> list[str]:
    changed = [
        p
        for p in git(
            "diff", "--name-only", "HEAD", branch, "--", "evidence/runs", "evidence/logs"
        ).splitlines()
        if p
    ]
    for path in changed:
        try:
            git("checkout", branch, "--", path)
        except subprocess.CalledProcessError:
            continue
    theirs = yaml.safe_load(git("show", f"{branch}:evidence/ledger.yaml")) or {}
    # Only the entries this run wrote belong to it: record() stamps each with the run's URL.
    run_id = branch.rsplit("-", 1)[-1]
    ledger = evidence.load()
    updated = []
    for key, entry in (theirs.get("entries") or {}).items():
        candidate = evidence.Entry(**entry)
        if candidate.status == "not_built" or not str(candidate.workflow_run or "").endswith(run_id):
            continue
        ledger.entries[key] = candidate
        updated.append(key)
    evidence.save(ledger)
    return updated


def main() -> None:
    for branch in sys.argv[1:]:
        print(branch, "->", merge(branch))
    readme = evidence.ROOT / "README.md"
    readme.write_text(
        evidence.render_into(readme.read_text(encoding="utf-8"), evidence.load()), encoding="utf-8"
    )


if __name__ == "__main__":
    main()
