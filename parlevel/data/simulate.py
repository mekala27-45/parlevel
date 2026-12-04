"""Simulated operating data for the fictional distributor, from a fixed seed.

Stock on hand, lead times, minimum order quantities and case pack multiples are not in
the public data. They are simulated here, deterministic for a given seed, and every row
carries Simulated = true.
"""

from __future__ import annotations

import hashlib
import random
from dataclasses import dataclass

SEED = 20261204

PLANNERS = {
    "pl-01": ("Planner Avery (fictional)", "whiskies"),
    "pl-02": ("Planner Brooks (fictional)", "white spirits"),
    "pl-03": ("Planner Casey (fictional)", "liqueurs and the rest"),
}
WHISKY_WORDS = ("WHISK", "BOURBON", "SCOTCH", "RYE")
WHITE_WORDS = ("VODKA", "GIN", "RUM", "TEQUILA", "MEZCAL")
ORDER_DAY_SETS = ("MON", "TUE", "WED", "THU", "MON,THU", "TUE,FRI")


def planner_for(category: str | None) -> str:
    text = (category or "").upper()
    if any(w in text for w in WHISKY_WORDS):
        return "pl-01"
    if any(w in text for w in WHITE_WORDS):
        return "pl-02"
    return "pl-03"


def _rng(*parts: object) -> random.Random:
    digest = hashlib.sha256("|".join(map(str, (SEED, *parts))).encode()).hexdigest()
    return random.Random(int(digest[:16], 16))  # noqa: S311  simulation, not security


@dataclass(frozen=True)
class VendorTerms:
    vendor_code: str
    lead_time_days: int
    min_order_cases: int
    order_days: str


@dataclass(frozen=True)
class StockPosition:
    item_number: str
    on_hand_cases: float
    on_order_cases: float
    avg_weekly_cases: float

    @property
    def weeks_of_cover(self) -> float | None:
        if self.avg_weekly_cases <= 0:
            return None
        return round((self.on_hand_cases + self.on_order_cases) / self.avg_weekly_cases, 2)


def vendor_terms(vendor_code: str) -> VendorTerms:
    r = _rng("vendor", vendor_code)
    return VendorTerms(
        vendor_code=vendor_code,
        lead_time_days=r.choice((3, 5, 7, 7, 10, 14, 21)),
        min_order_cases=r.choice((5, 10, 10, 20, 25, 40, 50)),
        order_days=r.choice(ORDER_DAY_SETS),
    )


def case_pack_multiple(item_number: str) -> int:
    """Cases must be ordered in multiples of this (pallet layers for fast movers)."""
    return _rng("pack", item_number).choice((1, 1, 1, 2, 5))


def stock_position(item_number: str, avg_weekly_cases: float) -> StockPosition:
    r = _rng("stock", item_number)
    weeks = r.uniform(0.4, 6.0)
    on_order = avg_weekly_cases * r.choice((0.0, 0.0, 0.5, 1.0, 2.0))
    return StockPosition(
        item_number=item_number,
        on_hand_cases=round(max(avg_weekly_cases * weeks, 0.0), 1),
        on_order_cases=round(on_order, 1),
        avg_weekly_cases=round(avg_weekly_cases, 2),
    )


def rule_risk(position: StockPosition, terms: VendorTerms, safety_weeks: float = 1.0) -> tuple[float, str]:
    """Before the demand model exists: risk from cover against lead time plus safety stock.

    Score is 0 when cover is at least twice what is needed, 1 when cover is zero.
    """
    needed = terms.lead_time_days / 7 + safety_weeks
    cover = position.weeks_of_cover
    if cover is None:
        return 0.0, "no recent demand"
    score = min(max(1 - cover / (2 * needed), 0.0), 1.0)
    reason = f"cover {cover} weeks against {round(needed, 2)} weeks of lead time plus safety"
    return round(score, 3), reason
