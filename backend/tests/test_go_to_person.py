"""Going to someone who isn't here is going to where they live; a bus that stalls still lets them walk home.
Run: python -m pytest -q tests/test_go_to_person.py"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import pytest                                                  # noqa: E402

from brain import action_resolver as R                         # noqa: E402


@pytest.fixture
def town(monkeypatch):
    woken = []
    monkeypatch.setattr("brain.cognition_scheduler.wake_character", lambda c, *a, **k: woken.append(c["id"]))
    p = lambda i, name, hh, b: {"id": i, "name": name, "household_id": hh, "building_id": b, "x": 0, "y": 0, "relationships": {}}   # noqa: E731
    m, e, s = p("m", "Marcus Bennett", "b", None), p("e", "Elena Bennett", "b", "home_b"), p("s", "Sofia Novak", "n", "home_n")
    m["relationships"] = {"s": {}}
    return {"tick": 1, "characters": {"m": m, "e": e, "s": s}, "buildings": [], "households": {
        "b": {"id": "b", "members": ["m", "e"], "home_id": "home_b"}, "n": {"id": "n", "members": ["s"], "home_id": "home_n"}}}, m, e, s, woken


def _go(w, c, to, kind="move"):
    a = {"type": kind, "target_description": to}
    return R.resolve_and_apply(c, w, a, {"interactable_props": [{"id": "bus", "template": "bus_stop_a"}]}), a.get("target")


@pytest.mark.parametrize("words", ["Elena Bennett", "towards Elena Bennett", "toward Elena Bennett, eating her meal, still scattered salad on her plate"])
def test_to_somebody_at_home(town, words):
    w, m, *_, woken = town
    assert _go(w, m, words) == (True, "building:home_b") and not woken


def test_to_a_friend_is_to_their_house_and_a_stranger_is_nobody(town):
    w, m, *_ = town
    assert _go(w, m, "Sofia") == (True, "building:home_n")
    m["relationships"] = {}
    assert _go(w, m, "Sofia") == (False, None)


def test_at_home_already(town):
    w, m, e, _, woken = town
    m["building_id"] = "home_b"
    assert _go(w, m, "Elena") == (True, "e")                   # in another room: they look for her
    assert _go(w, e, "Marcus", "jog_to") == (True, "m")
    m["building_id"] = None                                    # he is out
    assert _go(w, e, "Marcus", "jog_to") == (False, None)
    assert "Marcus isn't here" in e["cognition"]["staged_knowledge"][-1] and woken == ["e"]


def test_a_stalled_bus_still_gets_them_home(monkeypatch):
    from systems import transit as T
    home = []
    monkeypatch.setattr(T, "_begin_walking_home", lambda c, w: home.append(c["id"]))
    monkeypatch.setattr("sim_loop._mark_dirty", lambda *a, **k: None)
    bus = {"id": "bus"}
    w = {"tick": 1, "characters": {"m": {"id": "m", "riding_bus_id": "bus", "travel_state": "on_bus_returning", "travel_mode": "bus"}}}
    T._force_resolve_stalled_bus(w, bus)
    assert home == ["m"]
