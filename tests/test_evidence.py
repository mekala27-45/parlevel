from pathlib import Path

import pytest

from parlevel import evidence


def test_ledger_loads_and_every_built_entry_has_a_raw_file() -> None:
    ledger = evidence.load()
    assert ledger.entries
    for key, entry in ledger.built().items():
        assert entry.raw, key
        assert (evidence.ROOT / entry.raw).is_file(), f"{key}: {entry.raw} is missing"


def test_readme_table_matches_the_ledger() -> None:
    text = (evidence.ROOT / "README.md").read_text(encoding="utf-8")
    assert text == evidence.render_into(text, evidence.load()), (
        "README ledger table is stale: run uv run python scripts/render_readme.py"
    )


def test_readme_first_line_is_the_personal_project_line() -> None:
    first = (evidence.ROOT / "README.md").read_text(encoding="utf-8").splitlines()[0]
    assert first.startswith("A personal project. Built in December 2026")


def test_built_entry_without_raw_file_is_rejected() -> None:
    with pytest.raises(ValueError):
        evidence.Entry(capability="x", status="ran_on_gcp")


def test_record_writes_raw_file_and_points_ledger_at_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ledger_path = tmp_path / "ledger.yaml"
    ledger_path.write_text("entries:\n  demo:\n    capability: Demo\n", "utf-8")
    monkeypatch.setattr(evidence, "RUNS_DIR", tmp_path / "runs")
    entry = evidence.record(
        "demo",
        status="local_only",
        raw_name="demo.json",
        raw_payload={"n": 1},
        numbers={"rows": 3},
        path=ledger_path,
    )
    assert entry.raw == "evidence/runs/demo.json"
    assert (tmp_path / "runs" / "demo.json").is_file()
    assert evidence.load(ledger_path).entries["demo"].numbers == {"rows": 3}


def test_results_page_matches_the_ledger() -> None:
    from scripts import build_site

    page = evidence.ROOT / "site" / "index.html"
    before = page.read_text(encoding="utf-8")
    build_site.main()
    assert page.read_text(encoding="utf-8") == before, (
        "site is stale: run uv run python scripts/build_site.py"
    )
    assert before.count(build_site.FIRST_LINE) == 1
