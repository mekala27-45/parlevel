"""The pipeline graph and the step entry point, with no cloud call."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

pytest.importorskip("sklearn")

from parlevel.model import pipeline


def test_compiled_graph_trains_only_after_the_data_passes_and_registers_only_on_promote(
    tmp_path: Path,
) -> None:
    pytest.importorskip("kfp")
    spec_path = tmp_path / "spec.json"
    pipeline.compile_pipeline(spec_path)
    spec = json.loads(spec_path.read_text())
    root = spec["root"]["dag"]["tasks"]
    assert set(root) == {"validate", "condition-1"}
    assert "pass" in json.dumps(root["condition-1"]["triggerPolicy"])
    inner = spec["components"]["comp-condition-1"]["dag"]["tasks"]
    assert {"train", "gate", "condition-2"} <= set(inner)
    assert "promote" in json.dumps(inner["condition-2"]["triggerPolicy"])
    register = spec["components"]["comp-condition-2"]["dag"]["tasks"]
    assert set(register) == {"register"}


def test_step_entry_point_passes_pairs_and_writes_the_word(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen = {}

    def fake(run_dir: str, state_dir: str, margin: float) -> str:
        seen.update(run_dir=run_dir, state_dir=state_dir, margin=margin)
        return "hold"

    monkeypatch.setitem(pipeline.STEPS, "gate", fake)
    result = tmp_path / "out" / "result"
    pipeline.step_main(["gate", str(result), "run_dir=gs://b/r/1", "state_dir=gs://b/s", "margin=0.05"])
    assert result.read_text() == "hold"
    assert seen == {"run_dir": "gs://b/r/1", "state_dir": "gs://b/s", "margin": 0.05}


def test_step_arguments_refuse_spaces() -> None:
    assert pipeline._pairs(a="x", b=1) == "a=x b=1"
    with pytest.raises(ValueError):
        pipeline._pairs(a="two words")


def test_the_bundle_holds_every_module_a_step_imports(tmp_path: Path) -> None:
    """A step container has only the bundled files, so the step entry point must import from them."""
    import shutil
    import subprocess
    import sys

    for rel in pipeline.BUNDLE_FILES:
        target = tmp_path / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(pipeline.ROOT / rel, target)
    code = (
        "import sys; sys.path.insert(0, '.'); import parlevel.model.pipeline as p, parlevel.model.checks, "
        "parlevel.model.task; print(p.__file__); print(sorted(p.STEPS))"
    )
    out = subprocess.run([sys.executable, "-c", code], cwd=tmp_path, capture_output=True, text=True)
    assert out.returncode == 0, out.stderr
    assert out.stdout.startswith(str(tmp_path))
    assert "validate" in out.stdout
