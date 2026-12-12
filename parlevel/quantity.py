"""The order quantity rule from the handbook, sections 2 to 4, in plain code.

Reorder point = expected weekly demand x (lead time in weeks + safety weeks for the velocity band).
The order brings available stock (on hand plus on order) up to the reorder point plus four weeks,
rounds up to the case pack multiple and stops at the 400 case line cap. When stock already covers
the target, the draft is the vendor minimum rounded up to the case pack, marked as covered, so the
planner can reject it.

The draft statement in parlevel/tools/tools-write.yaml applies the same rule in SQL, so the
model never chooses a quantity. The fixture draft tool uses this module, and
tests/test_toolbox.py checks on the Spanner emulator that the statement and this module agree.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

WEEKS_BEYOND_REORDER_POINT = 4.0
LINE_CAP_CASES = 400


@dataclass(frozen=True)
class OrderQuantity:
    cases: int
    band: str
    safety_weeks: float
    target_cases: float
    available_cases: float
    covered: bool
    capped: bool


def velocity_band(avg_weekly_cases: float) -> tuple[str, float]:
    """Handbook section 3: band and safety stock in weeks."""
    if avg_weekly_cases > 100:
        return "A", 1.0
    if avg_weekly_cases >= 20:
        return "B", 1.5
    return "C", 2.0


def round_up_to_pack(cases: float, pack: int) -> int:
    pack = max(int(pack), 1)
    return math.ceil(cases / pack - 1e-9) * pack


def order_quantity(
    *,
    avg_weekly_cases: float,
    on_hand_cases: float,
    on_order_cases: float,
    lead_time_days: int,
    case_pack: int,
    min_order_cases: int,
    cap: int = LINE_CAP_CASES,
) -> OrderQuantity:
    if avg_weekly_cases < 0 or on_hand_cases < 0 or on_order_cases < 0:
        raise ValueError("demand and stock cannot be negative")
    if lead_time_days < 0:
        raise ValueError("lead time cannot be negative")
    band, safety = velocity_band(avg_weekly_cases)
    target = avg_weekly_cases * (lead_time_days / 7 + safety + WEEKS_BEYOND_REORDER_POINT)
    available = on_hand_cases + on_order_cases
    shortfall = target - available
    covered = shortfall <= 0
    raw = float(min_order_cases) if covered else shortfall
    cases = max(round_up_to_pack(raw, case_pack), round_up_to_pack(1, case_pack))
    largest = (cap // max(case_pack, 1)) * max(case_pack, 1)
    capped = cases > largest
    return OrderQuantity(
        cases=min(cases, largest),
        band=band,
        safety_weeks=safety,
        target_cases=round(target, 2),
        available_cases=round(available, 2),
        covered=covered,
        capped=capped,
    )
