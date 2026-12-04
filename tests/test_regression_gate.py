"""The regression gate: replays the last live golden run with no cloud call."""

import pytest

from parlevel.evals import runner


@pytest.mark.skipif(not runner.LATEST.exists(), reason="no live golden recording yet")
def test_replayed_score_does_not_drop() -> None:
    result = runner.replay()
    assert result["replayed_accuracy"] >= result["recorded_accuracy"], result
    assert not result["verifier_changes"], result["verifier_changes"]
