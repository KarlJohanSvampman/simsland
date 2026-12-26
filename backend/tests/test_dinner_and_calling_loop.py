"""Live 2026-12-26: at four in the afternoon Daniel set off to the kitchen "to start dinner" (his window opened at 18:15),
and called for Pamela again as soon as she was out of sight, every thirty seconds. Run: python -m pytest -q
tests/test_dinner_and_calling_loop.py"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import brain.cognition_scheduler                               # noqa: E402,F401
import systems.house_search as H                               # noqa: E402
import systems.whereabouts as W                                # noqa: E402


def _world():
    a = {"id": "d", "name": "Daniel Martinez", "first_name": "Daniel", "household_id": "hh", "_in_building": "h2",
         "x": 1, "y": 1, "perception": {"visible_people": []}, "activity": None,
         "active_intentions": [{"type": "call_person", "target_id": "p", "priority": 41}],
         "last_seen": {"p": {"room_id": "h2:bedroom", "building_id": "h2", "x": 6, "y": 6, "tick": 990}}}
    b = {"id": "p", "name": "Pamela Martinez", "first_name": "Pamela", "_in_building": "h2", "x": 6, "y": 6}
    return {"tick": 1000, "characters": {"d": a, "p": b}, "households": {"hh": {"building_ids": ["h2"]}}}, a, b


def test_found_once_is_found(monkeypatch):
    w, a, b = _world()
    monkeypatch.setattr("systems.action_router._route_move", lambda *x, **k: None)
    calls = []
    monkeypatch.setattr("systems.reach_out.reach_out", lambda *x, **k: calls.append(1))
    assert H.should_search(a, w, "p")
    H._found(a, w, b)
    assert not a["active_intentions"]                          # meant to call her: found her
    a["active_intentions"] = [{"type": "seek_comfort", "target_id": "p"}]
    a["last_seen"]["p"]["tick"] = w["tick"] = 1030             # seen again, then out of sight on the way to the kitchen
    assert not H.should_search(a, w, "p") and not W.check_ask_whereabouts(a, w) and not calls
    w["tick"] = 1000 + H.FOUND_VALID_S + 60
    assert H.should_search(a, w, "p")                          # a good while later: look for her again


def test_nobody_looks_for_someone_they_avoid():
    w, a, _ = _world()
    a["active_intentions"] = [{"type": "avoid_person", "target_id": "p"}]
    assert W._pending_target(a, w) is None


def test_calling_out_is_not_a_phone_call():
    from brain.plans import intentions_from_plan
    w, a, _ = _world()
    kinds = lambda s: [i["type"] for i in intentions_from_plan(a, w, [s])]
    assert "call_person" not in kinds("I'll call out to Pamela to let her know what's happening")
    assert "call_person" in kinds("call Pamela")


def test_dinner_hours_away_is_not_the_focus():
    import brain.intentions as I
    from brain.context_builder import _sec_intentions, _todo_line
    w, a, _ = _world()
    w.update(tick=10000, calendar={"minute_of_day": 16 * 60 + 13})
    I.set_current_tick(10000) if hasattr(I, "set_current_tick") else setattr(I, "_CURRENT_TICK", 10000)
    dinner = {"type": "expectation:make_dinner", "category": "schedule", "priority": 100,
              "reason": "You still need to make dinner.", "window_start_tick": 10000 + 122 * 60,
              "window_end_tick": 10000 + 182 * 60}
    drink = {"type": "drink", "category": "survival", "priority": 50, "reason": "thirsty"}
    a["active_intentions"] = [dinner, drink]
    a["selected_situation"] = {"situations": [dinner]}
    assert "18:15" in _todo_line(dinner, w)
    focus = _sec_intentions(a, w)
    assert "make_dinner" not in focus and "drink" in focus
    I._CURRENT_TICK = w["tick"] = 10000 + 70 * 60              # within the hour: time to think about it
    assert "not yet" not in _todo_line(dinner, w) and "make_dinner" in _sec_intentions(a, w)
    I._CURRENT_TICK = 0
