"""Texts reach sleepers; a new call isn't swallowed by an old one; only children ask to be fed (live, 2026-12-15).
Run: python -m pytest -q tests/test_comms_delivery.py"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def test_only_a_child_asks_to_be_fed():
    from brain.actionplans.resolvers import caretaker_home
    w = {"households": {"h": {"members": ["m", "p", "k"]}},
         "characters": {"m": {"id": "m", "age": 28, "household_id": "h", "building_id": "b"},
                        "p": {"id": "p", "age": 29, "household_id": "h", "building_id": "b"},
                        "k": {"id": "k", "age": 6, "household_id": "h", "building_id": "b"}}}
    assert not caretaker_home(w["characters"]["m"], w)
    assert caretaker_home(w["characters"]["k"], w)


def test_duty_wake_drops_a_grown_up(monkeypatch):
    import systems.exhaustion as X
    monkeypatch.setattr(X, "_asleep", lambda c: True)
    monkeypatch.setattr(X, "rest_accepted", lambda c, w: False)
    monkeypatch.setattr(X, "daytime", lambda c, w: True)
    m = {"id": "m", "age": 28, "_awaiting_caregiver": {"need": "hunger"}, "building_id": "b"}
    p = {"id": "p", "age": 29, "building_id": "b",
         "active_intentions": [{"type": "feed_child_m", "child_id": "m"}, {"type": "sleep"}]}
    monkeypatch.setattr(X, "duties", lambda c: [{"child_id": "m"}])
    w = {"tick": 100000, "characters": {"m": m, "p": p}}
    assert not X.should_wake_for_duty(p, w)
    assert "_awaiting_caregiver" not in m and [i["type"] for i in p["active_intentions"]] == ["sleep"]


def test_stale_call_is_ended():
    import systems.action_router as AR
    conv = {"id": "c1", "active": True, "history": [{"speaker": "a"}], "participants": ["a", "r"], "medium": "call"}
    w = {"tick": 5, "conversations": {"c1": conv}, "characters": {}}
    AR._end_stale_call(w, conv)
    assert conv["active"] is False


def test_guest_goes_home_to_sleep(monkeypatch):
    import systems.action_router as AR
    import systems.guests as G
    gone = []

    def fake_depart(c, world, line=None, memory=None, escorted=False):
        gone.append(line)
        c["travel_state"] = "walking_home"
    monkeypatch.setattr(G, "depart", fake_depart)
    monkeypatch.setattr(AR, "_sleep_duration_ticks_scheduled", lambda c, w: 3600)
    c = {"id": "m", "x": 5, "y": 5, "body": {"fatigue": 80}, "_in_building": "carters",
         "guest_visit": {"building_id": "carters", "household_id": "h2"}}
    AR._route_sleep(c, {"tick": 1, "props": [], "characters": {"m": c}}, {"type": "sleep"})
    assert gone and not c.get("activity")
