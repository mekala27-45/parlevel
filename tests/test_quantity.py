from hypothesis import given
from hypothesis import strategies as st

from parlevel import quantity


def test_velocity_bands_follow_the_handbook() -> None:
    assert quantity.velocity_band(124) == ("A", 1.0)
    assert quantity.velocity_band(100) == ("B", 1.5)
    assert quantity.velocity_band(20) == ("B", 1.5)
    assert quantity.velocity_band(19.9) == ("C", 2.0)


def test_shortfall_is_rounded_up_to_the_case_pack() -> None:
    # 43 a week, 7 day lead time, band B: 43 x (1 + 1.5 + 4) = 279.5 target, 30 available.
    q = quantity.order_quantity(
        avg_weekly_cases=43,
        on_hand_cases=30,
        on_order_cases=0,
        lead_time_days=7,
        case_pack=5,
        min_order_cases=40,
    )
    assert q.cases == 250
    assert q.band == "B" and not q.covered and not q.capped


def test_a_large_shortfall_stops_at_the_line_cap_on_a_pack_multiple() -> None:
    q = quantity.order_quantity(
        avg_weekly_cases=124,
        on_hand_cases=96,
        on_order_cases=0,
        lead_time_days=7,
        case_pack=3,
        min_order_cases=40,
    )
    assert q.capped and q.cases == 399


def test_covered_stock_drafts_the_vendor_minimum_and_says_so() -> None:
    q = quantity.order_quantity(
        avg_weekly_cases=10,
        on_hand_cases=500,
        on_order_cases=0,
        lead_time_days=7,
        case_pack=2,
        min_order_cases=25,
    )
    assert q.covered and q.cases == 26


@given(
    st.floats(min_value=0, max_value=2000),
    st.floats(min_value=0, max_value=5000),
    st.floats(min_value=0, max_value=2000),
    st.integers(min_value=0, max_value=60),
    st.sampled_from([1, 2, 5]),
    st.integers(min_value=1, max_value=60),
)
def test_every_quantity_is_a_pack_multiple_within_the_cap(
    weekly: float, on_hand: float, on_order: float, lead: int, pack: int, minimum: int
) -> None:
    q = quantity.order_quantity(
        avg_weekly_cases=weekly,
        on_hand_cases=on_hand,
        on_order_cases=on_order,
        lead_time_days=lead,
        case_pack=pack,
        min_order_cases=minimum,
    )
    assert q.cases % pack == 0
    assert pack <= q.cases <= quantity.LINE_CAP_CASES
