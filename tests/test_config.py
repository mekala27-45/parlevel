import json

from parlevel import evidence
from parlevel.config import Settings


def test_default_models_are_ones_this_project_could_list() -> None:
    listed = json.loads((evidence.RUNS_DIR / "models.json").read_text(encoding="utf-8"))["models"]
    s = Settings()
    assert s.model_flash in listed, s.model_flash
    assert s.model_lite in listed, s.model_lite
