"""Plain functions behind the streaming job: parse, lateness, rolling days, feature row, risk.

No Beam import here, so the rules are tested on their own and the Beam job stays thin.

Rules, as stated in the README:
- A message is malformed when it is not JSON, or misses a field, or a field has the wrong form.
- An event is late when its date is more than LATE_DAYS older than the newest date already seen
  for its item. A late event is written to the dead letter table with the reason late and is not
  scored. It does not change the rolling sums.
- The rolling sum for an item covers the WINDOW_DAYS days that end on the event's date. Days
  older than that are removed from state by an event time timer.
- The feature row is the item's last weekly feature row from features_weekly, with lag_1
  replaced by the live rolling sum. The model then predicts cases for the next week.
- Risk compares stock on hand plus on order with that prediction:
  score = 1 - cover_weeks / COVER_WEEKS_FOR_ZERO_RISK, clipped to 0..1.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import re
from typing import Any

LATE_DAYS = 2
WINDOW_DAYS = 7
COVER_WEEKS_FOR_ZERO_RISK = 4.0
ITEM = re.compile(r"^[0-9]{1,8}$")
FEATURES = [
    "lag_1", "lag_2", "lag_4", "lag_8", "lag_52", "mean_4", "mean_8", "std_8", "unit_cost", "pack",
    "trend", "weeks_since_order", "new_item", "is_holiday_week", "category", "vendor_code", "item_number",
]  # fmt: skip


def message_id(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()[:32]


def parse(raw: bytes) -> tuple[dict[str, Any] | None, str | None]:
    """Returns (event, None) for a good message and (None, reason) for a malformed one."""
    try:
        msg = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return None, "malformed: not json"
    if not isinstance(msg, dict):
        return None, "malformed: not an object"
    for name in ("event_id", "item_number", "event_date", "cases", "store", "published_ms"):
        if name not in msg:
            return None, f"malformed: missing {name}"
    if not isinstance(msg["event_id"], str) or not msg["event_id"]:
        return None, "malformed: event_id"
    if not ITEM.match(str(msg["item_number"])):
        return None, "malformed: item_number"
    try:
        day = dt.date.fromisoformat(str(msg["event_date"]))
    except ValueError:
        return None, "malformed: event_date"
    try:
        cases = float(msg["cases"])
        published_ms = int(msg["published_ms"])
    except (TypeError, ValueError):
        return None, "malformed: number"
    if cases < 0:
        return None, "malformed: negative cases"
    return {
        "event_id": msg["event_id"],
        "item_number": str(msg["item_number"]),
        "event_date": day.isoformat(),
        "cases": cases,
        "store": str(msg["store"]),
        "published_ms": published_ms,
    }, None


def is_late(event_date: str, newest_date: str | None) -> bool:
    if newest_date is None:
        return False
    return dt.date.fromisoformat(event_date) < dt.date.fromisoformat(newest_date) - dt.timedelta(
        days=LATE_DAYS
    )


def add_day(days: dict[str, float], event_date: str, cases: float) -> dict[str, float]:
    out = dict(days)
    out[event_date] = round(out.get(event_date, 0.0) + cases, 4)
    return out


def expire(days: dict[str, float], up_to: str) -> dict[str, float]:
    """Keep only the days inside the window that ends on up_to."""
    end = dt.date.fromisoformat(up_to)
    start = end - dt.timedelta(days=WINDOW_DAYS - 1)
    return {d: v for d, v in days.items() if dt.date.fromisoformat(d) >= start}


def window_total(days: dict[str, float], ending: str) -> float:
    end = dt.date.fromisoformat(ending)
    start = end - dt.timedelta(days=WINDOW_DAYS - 1)
    return round(sum(v for d, v in days.items() if start <= dt.date.fromisoformat(d) <= end), 4)


def feature_row(base: dict[str, Any], live_7d: float) -> dict[str, Any]:
    row = {k: base.get(k) for k in FEATURES}
    row["lag_1"] = live_7d
    return row


def risk(on_hand: float, on_order: float, predicted_next_week: float) -> tuple[float, float]:
    """Returns (score, cover_weeks)."""
    cover = (on_hand + on_order) / max(predicted_next_week, 0.1)
    score = min(1.0, max(0.0, 1.0 - cover / COVER_WEEKS_FOR_ZERO_RISK))
    return round(score, 3), round(cover, 2)
