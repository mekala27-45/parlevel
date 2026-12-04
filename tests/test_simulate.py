from hypothesis import given
from hypothesis import strategies as st

from parlevel.data import simulate


def test_simulation_is_deterministic_for_the_seed() -> None:
    assert simulate.vendor_terms("Vendor 014") == simulate.vendor_terms("Vendor 014")
    assert simulate.stock_position("11788", 50) == simulate.stock_position("11788", 50)


def test_planner_groups() -> None:
    assert simulate.planner_for("STRAIGHT BOURBON WHISKIES") == "pl-01"
    assert simulate.planner_for("AMERICAN VODKAS") == "pl-02"
    assert simulate.planner_for("CREAM LIQUEURS") == "pl-03"
    assert simulate.planner_for(None) == "pl-03"


@given(st.text(min_size=1, max_size=10), st.floats(min_value=0.1, max_value=5000))
def test_rule_risk_is_between_zero_and_one(item: str, weekly: float) -> None:
    pos = simulate.stock_position(item, weekly)
    score, _ = simulate.rule_risk(pos, simulate.vendor_terms("Vendor 001"))
    assert 0.0 <= score <= 1.0


def test_no_cover_means_highest_risk() -> None:
    pos = simulate.StockPosition("x", on_hand_cases=0, on_order_cases=0, avg_weekly_cases=10)
    assert simulate.rule_risk(pos, simulate.vendor_terms("Vendor 001"))[0] == 1.0
