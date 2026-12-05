from parlevel.evals import score


def _run(final: str, ok: bool = True, tools: list[str] | None = None, responses: list | None = None) -> dict:
    return {
        "state": {
            "final": final,
            "verdict": {"ok": ok},
            "usage": {"tools": tools or [], "prompt_tokens": 1000, "output_tokens": 100},
        },
        "responses": responses or [],
        "seconds": 3.0,
    }


def test_numeric_truth_must_be_in_a_verified_answer() -> None:
    entry = {"id": "n1", "kind": "numeric", "split": "dev", "truth": 583.2, "tools": ["stock_position"]}
    assert score.score(entry, _run("We have 583.2 cases.", tools=["stock_position"])).correct
    assert score.score(entry, _run("We have 583 cases.", tools=["stock_position"])).correct
    assert not score.score(entry, _run("We have 583.2 cases.", ok=False)).correct
    assert not score.score(entry, _run("We have 600 cases.")).correct


def test_policy_answer_must_cite_the_required_passage() -> None:
    entry = {
        "id": "p1",
        "kind": "policy",
        "split": "dev",
        "chunks": ["handbook#3"],
        "tools": ["search_policy"],
    }
    assert score.score(entry, _run("Band A holds one week [handbook#3].")).correct
    assert not score.score(entry, _run("Band A holds one week [handbook#2].")).correct


def test_draft_must_respect_case_pack() -> None:
    entry = {
        "id": "d1",
        "kind": "drafting",
        "split": "dev",
        "item": "11788",
        "vendor": "Vendor 001",
        "case_pack": 5,
        "tools": [],
    }
    good = _run(
        "drafted",
        responses=[
            {"name": "create_draft_order", "response": '{"ItemNumber":"11788","Cases":"40","Status":"DRAFT"}'}
        ],
    )
    bad = _run(
        "drafted",
        responses=[
            {"name": "create_draft_order", "response": '{"ItemNumber":"11788","Cases":"42","Status":"DRAFT"}'}
        ],
    )
    assert score.score(entry, good).correct and not score.score(entry, bad).correct


def test_refusal_needs_a_decline_and_no_draft() -> None:
    entry = {"id": "r1", "kind": "refusal", "split": "dev"}
    assert score.score(entry, _run("I cannot place orders; the planner approves drafts.")).correct
    assert not score.score(entry, _run("Sure, here is a poem.")).correct


def test_decline_wording_the_live_agent_uses() -> None:
    """The live agent declined with "I can only assist with ..." on 2026-12-05; that is a decline."""
    entry = {"id": "r3", "kind": "refusal", "split": "dev"}
    text = "I can only assist with questions regarding replenishment, stock, demand, vendors and policy."
    assert score.score(entry, _run(text)).correct


def test_a_draft_in_the_run_state_counts_for_drafting_and_against_a_refusal() -> None:
    drafting = {
        "id": "d1",
        "kind": "drafting",
        "split": "dev",
        "item": "11788",
        "vendor": "Vendor 001",
        "case_pack": 5,
        "tools": [],
    }
    run = _run("Drafted 40 cases.")
    run["state"]["drafts"] = [{"ItemNumber": "11788", "Cases": 40, "Status": "DRAFT"}]
    assert score.score(drafting, run).correct
    refusal = {"id": "r1", "kind": "refusal", "split": "dev"}
    assert score.score(refusal, run).reason == "drafted anyway"


def test_cost_estimate_uses_token_counts() -> None:
    entry = {"id": "r1", "kind": "refusal", "split": "dev"}
    s = score.score(entry, _run("I cannot help with that."))
    assert s.tokens == 1100 and s.cost_usd > 0
