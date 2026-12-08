"""Shifts: no discretionary trip that runs into today's shift; a missed start can still be made late; past that,
they know they missed it and want to explain. Shopping buys only what they want, if they can afford it."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from systems import offgrid as O
from systems import wants as W


def _world(minute):
    return {"tick": 100000, "calendar": {"year": 2026, "month": 12, "day": 7, "minute_of_day": minute,
                                         "weekday": "Monday", "hour": minute // 60},
            "characters": {}, "households": {}}


def _patrick(monkeypatch):
    c = {"id": "p", "name": "Patrick", "employed": True, "expectations": {"go_to_work": {"satisfied_this_period": False}}}
    monkeypatch.setattr(O, "_todays_schedule_blocks",
                        lambda c, w: [{"start": "09:00", "end": "13:00", "activity": "work"}])
    return c


def test_no_shopping_into_the_shift(monkeypatch):
    c = _patrick(monkeypatch)
    w = _world(8 * 60 + 30)
    assert O._would_miss_shift(c, w, 71)
    assert not O._would_miss_shift(c, _world(6 * 60), 45)
    assert O._would_miss_shift(c, _world(10 * 60), 30)             # during it
    assert not O._would_miss_shift(c, _world(13 * 60 + 5), 60)     # after it
    assert not O.send_offgrid(c, w, "shopping", 71)
    assert "miss your shift" in c["cognition"]["staged_knowledge"][-1]
    c["expectations"]["go_to_work"]["satisfied_this_period"] = True
    assert not O._would_miss_shift(c, w, 71)


def test_late_then_missed(monkeypatch):
    c = _patrick(monkeypatch)
    assert O.late_for_shift(c, _world(9 * 60 + 41))
    assert not O.late_for_shift(c, _world(11 * 60 + 30))
    assert not O.notice_missed_shift(c, _world(10 * 60))
    w = _world(11 * 60 + 30)
    assert O.notice_missed_shift(c, w)
    assert any(i["type"] == "explain_absence" for i in c["active_intentions"])
    assert "missed work today" in c["cognition"]["staged_knowledge"][-1]
    assert not O.notice_missed_shift(c, w)                          # once a day


def _shop_world():
    w = _world(15 * 60)
    w["market"] = {"catalog": {
        "wetsuit": {"type": "item", "name": "Wetsuit", "category": "sports", "current_price": 147.0},
        "winter_jacket": {"type": "item", "name": "Winter Jacket", "category": "clothing", "current_price": 60.0},
        "fleece_jacket": {"type": "item", "name": "Fleece Jacket", "category": "clothing", "current_price": 35.0}}}
    w["households"]["h"] = {"id": "h", "members": ["p"], "bills_due": []}
    return w


def test_shopping_buys_only_wants(monkeypatch):
    import systems.procurement as P
    bought = []
    monkeypatch.setattr(P, "purchase_from_catalog", lambda c, h, w, tid, method="in_person": bought.append(tid) or True)
    monkeypatch.setattr(W, "spendable", lambda c, w: 50.0)
    import systems.choice as CH
    monkeypatch.setattr(CH, "choose", lambda c, w, cat, opts, occasion=None: opts[0])
    w = _shop_world()
    c = {"id": "p", "household_id": "h", "active_intentions": []}
    assert W.buy_wants(c, w["households"]["h"], w) == [] and not bought      # nothing wanted: nothing bought
    c["active_intentions"].append({"type": "seek_warmer_clothes", "reason": "You're cold."})
    got = W.buy_wants(c, w["households"]["h"], w)
    assert bought == ["fleece_jacket"] and got == [("Fleece Jacket", 35.0)] and not c["wants"]   # the $60 one is over budget
    W.add_want(c, w, "wetsuit", "for fun")
    w["households"]["h"]["bills_due"] = [{"type": "weekly", "paid": False}]
    assert W.buy_wants(c, w["households"]["h"], w) == []                       # behind on bills: essentials only


def test_want_action():
    w = _shop_world()
    c = {"id": "p"}
    W.want_action(c, w, "a phone charger, mine broke")
    assert c["wants"][0]["what"] == "a phone charger" and c["wants"][0]["why"] == "mine broke"


def test_want_to_buy_is_for_things():
    from systems import wants as W
    w = {"tick": 1, "characters": {"a": {"first_name": "Anthony", "name": "Anthony Carter"}},
         "market": {"catalog": {"jacket_warm": {"name": "Warm jacket", "category": "clothing", "current_price": 60}}}}
    c = {"id": "r"}
    assert W.want_action(c, w, "need to get Anthony to help with dinner") is None
    assert W.want_action(c, w, "warm jacket, it's cold") and W.want_action(c, w, "flowers for Anthony")
    assert [x["what"] for x in c["wants"]] == ["warm jacket", "flowers for Anthony"]
