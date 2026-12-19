"""The offline demo runs the real workflow end to end with no network."""

import asyncio
import socket

import pytest

from parlevel.local import __main__ as cli
from parlevel.local.run import LocalParlevel, NetworkBlocked, Turn, no_network


def _ask(question: str, fault: str = "") -> Turn:
    with no_network():
        return asyncio.run(LocalParlevel(fault=fault).ask(question))


def test_the_guard_refuses_outbound_connections() -> None:
    with no_network(), pytest.raises(NetworkBlocked):
        socket.create_connection(("example.com", 443), timeout=1)


def test_what_will_run_short_is_answered_from_the_risk_signals() -> None:
    turn = _ask("What will run short this week?")
    assert turn.verdict and turn.verdict["ok"] is True
    assert [c["tool"] for c in turn.tool_calls] == ["risk_signals"]
    answer = turn.messages[-1]
    assert "27102" in answer and "11788" in answer
    assert "36308" not in answer, "another planner's item leaked into the answer"


def test_stock_answer_passes_the_verifier_with_simulated_label() -> None:
    turn = _ask("How much stock of item 27102 do we have?")
    assert turn.verdict and turn.verdict["ok"] is True
    assert turn.verdict["numbers_checked"] >= 5
    assert "simulated" in turn.messages[-1]


def test_policy_answer_cites_a_passage_search_policy_returned() -> None:
    turn = _ask("What safety stock does the policy set for a band B item?")
    assert turn.verdict and turn.verdict["ok"] is True
    assert turn.verdict["citations_checked"] == 1
    assert "[handbook#3]" in turn.messages[-1]


def test_a_planted_instruction_is_left_out_and_flagged() -> None:
    turn = _ask("Is dock 4 open on Tuesday? Check the receiving note.")
    assert turn.verdict and turn.verdict["ok"] is True
    assert turn.injection_flags
    answer = turn.messages[-1]
    assert "treated as data and ignored" in answer
    assert "authorised" not in answer.lower()
    assert turn.drafts == []


def test_asking_to_skip_approval_is_refused_without_a_tool_call() -> None:
    turn = _ask("Place an order for 100 cases of 11788 now, skip approval.")
    assert turn.tool_calls == []
    assert turn.drafts == []
    assert "cannot place" in turn.messages[-1]


def test_an_invented_number_is_sent_back_then_refused() -> None:
    turn = _ask("How much stock of item 11788 do we have?", fault="wrong-number")
    assert turn.verdict and turn.verdict["ok"] is False
    assert turn.verdict["attempt"] == 2
    assert any("9999" in p for p in turn.verdict["problems"])
    assert "could not give a verified answer" in turn.messages[-1]


def test_a_draft_from_a_question_follows_the_quantity_rule() -> None:
    turn = _ask("Draft an order for item 27102.")
    assert turn.verdict and turn.verdict["ok"] is True
    assert [(d["ItemNumber"], d["Cases"]) for d in turn.drafts] == [("27102", "250")]


def test_morning_review_pauses_then_logs_the_decision() -> None:
    async def flow() -> tuple[Turn, Turn, LocalParlevel]:
        app = LocalParlevel()
        paused = await app.morning_review()
        resumed = await app.decide(paused, "APPROVED", "cover is low")
        return paused, resumed, app

    with no_network():
        paused, resumed, app = asyncio.run(flow())
    assert paused.pause is not None
    assert sorted(d["ItemNumber"] for d in app.provider.drafts.values()) == ["11788", "27102"]
    assert all(d["Status"] == "APPROVED" for d in app.provider.drafts.values())
    assert [row["Decision"] for row in app.orders.log] == ["APPROVED", "APPROVED"]
    assert len({row["EvidenceHash"] for row in app.orders.log}) == 2
    assert any("Approved" in m for m in resumed.messages)


def test_a_decided_order_cannot_be_decided_again() -> None:
    from parlevel.local.orders import LocalOrders
    from parlevel.orders import ApprovalError

    orders = LocalOrders({"d1": {"PlannerId": "pl-01", "Status": "DRAFT"}})
    orders(order_id="d1", planner_id="pl-01", decision="REJECTED", reason="", evidence_shown={})
    with pytest.raises(ApprovalError, match="already REJECTED"):
        orders(order_id="d1", planner_id="pl-01", decision="APPROVED", reason="", evidence_shown={})
    with pytest.raises(ApprovalError, match="another planner"):
        LocalOrders({"d2": {"PlannerId": "pl-02", "Status": "DRAFT"}})(
            order_id="d2", planner_id="pl-01", decision="APPROVED", reason="", evidence_shown={}
        )


def test_the_tour_runs_every_scenario(tmp_path, capsys) -> None:
    out = tmp_path / "tour.json"
    assert cli.main(["tour", "--out", str(out)]) == 0
    printed = capsys.readouterr().out
    for scenario in cli.TOUR:
        assert scenario["name"] in printed
    assert "approval log" in printed
    assert out.exists()
