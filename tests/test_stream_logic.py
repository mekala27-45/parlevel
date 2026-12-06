"""Streaming rules, without Beam."""

from __future__ import annotations

import json

from parlevel.stream import logic


def _msg(**over: object) -> bytes:
    base = {
        "event_id": "e1",
        "item_number": "11788",
        "event_date": "2026-04-21",
        "cases": 3.0,
        "store": "2633",
        "published_ms": 1,
    }
    base.update(over)
    return json.dumps(base).encode()


def test_good_and_malformed_messages() -> None:
    event, reason = logic.parse(_msg())
    assert reason is None and event is not None and event["cases"] == 3.0
    assert logic.parse(b"{not json")[1] == "malformed: not json"
    assert logic.parse(_msg(item_number="abc"))[1] == "malformed: item_number"
    assert logic.parse(_msg(event_date="21/04/2026"))[1] == "malformed: event_date"
    assert logic.parse(_msg(cases=-1))[1] == "malformed: negative cases"
    assert logic.parse(json.dumps({"event_id": "x"}).encode())[1] == "malformed: missing item_number"


def test_lateness_rule() -> None:
    assert logic.is_late("2026-04-20", None) is False
    assert logic.is_late("2026-04-24", "2026-04-26") is False
    assert logic.is_late("2026-04-23", "2026-04-26") is True


def test_rolling_window_and_expiry() -> None:
    days: dict[str, float] = {}
    for day, cases in [("2026-04-14", 9.0), ("2026-04-20", 2.0), ("2026-04-21", 3.0), ("2026-04-21", 1.0)]:
        days = logic.add_day(days, day, cases)
    assert logic.window_total(days, "2026-04-21") == 6.0
    assert logic.expire(days, "2026-04-21") == {"2026-04-20": 2.0, "2026-04-21": 4.0}


def test_feature_row_and_risk() -> None:
    row = logic.feature_row({"lag_1": 100.0, "lag_2": 90.0, "item_number": "11788"}, live_7d=55.0)
    assert row["lag_1"] == 55.0 and row["lag_2"] == 90.0 and set(row) == set(logic.FEATURES)
    assert logic.risk(on_hand=10, on_order=0, predicted_next_week=10) == (0.75, 1.0)
    assert logic.risk(on_hand=100, on_order=0, predicted_next_week=10)[0] == 0.0


def test_held_back_events_are_late_by_the_rule() -> None:
    import datetime as dt

    from parlevel.stream import demo

    start = dt.date(2026, 4, 20)
    orders = [
        {
            "invoice_line_id": f"L{i}",
            "item_number": str(100 + i % 5),
            "store_number": 1,
            "order_date": start + dt.timedelta(days=i % 5),
            "cases": 1.0,
        }
        for i in range(200)
    ] + [
        {
            "invoice_line_id": f"X{i}",
            "item_number": "100",
            "store_number": 2,
            "order_date": start + dt.timedelta(days=d),
            "cases": 1.0,
        }
        for i, d in enumerate([0, 1, 4])
    ]
    plan = demo.plan_messages(orders)
    last = max(o["order_date"] for o in orders).isoformat()
    assert plan["counts"]["late"] > 0
    for payload, _ in plan["late"]:
        event = json.loads(payload)
        assert logic.is_late(event["event_date"], last)
