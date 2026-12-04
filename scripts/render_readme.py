"""Rewrite the ledger table in README.md from evidence/ledger.yaml."""

from __future__ import annotations

from parlevel import evidence


def main() -> None:
    readme = evidence.ROOT / "README.md"
    text = readme.read_text(encoding="utf-8")
    readme.write_text(evidence.render_into(text, evidence.load()), encoding="utf-8")


if __name__ == "__main__":
    main()
