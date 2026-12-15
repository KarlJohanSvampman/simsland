"""Looking for someone at home: search the house, calling their name, before asking anyone (the user, 2026-12-15).
Run: python -m pytest -q tests/test_house_search.py"""
import os
import random
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import systems.house_search as H                              # noqa: E402


def _setup():
    a = {"id": "a", "name": "Rachel Martinez", "first_name": "Rachel", "household_id": "hh", "_in_building": "h2",
         "x": 1, "y": 1, "perception": {"visible_people": []},
         "last_seen": {"b": {"room_id": "h2:bedroom_1", "building_id": "h2", "x": 5, "y": 5, "tick": 100}}}
    b = {"id": "b", "name": "Pamela Martinez", "first_name": "Pamela", "_in_building": "h2", "x": 6, "y": 6}
    w = {"tick": 200, "characters": {"a": a, "b": b}, "households": {"hh": {"building_ids": ["h2"]}}}
    return w, a, b


def test_should_search_only_when_seen_here_and_not_out_since():
    w, a, b = _setup()
    assert H.should_search(a, w, "b")
    H.note_left(a, w, "h2")                                  # went out after the sighting (tick 200 > 100)
    assert not H.should_search(a, w, "b")
    a.pop("_left_building")
    a["last_seen"]["b"]["building_id"] = "work"              # last seen elsewhere
    assert not H.should_search(a, w, "b")
    a["last_seen"]["b"]["building_id"] = "h2"
    a["perception"]["visible_people"] = [{"id": "b"}]        # right there
    assert not H.should_search(a, w, "b")
    a["perception"]["visible_people"] = []
    a["last_seen"]["b"]["searched_tick"] = 150               # already searched since: ask / call instead
    assert not H.should_search(a, w, "b")
    a["_in_building"] = None                                 # not at home
    a["last_seen"]["b"].pop("searched_tick")
    assert not H.should_search(a, w, "b")


def test_yell_heard_and_answered(monkeypatch):
    w, a, b = _setup()
    a["_house_search"] = {"target": "b", "rooms": ["h2:bedroom_1"], "visited": [], "started": 200, "last_yell": 0}
    monkeypatch.setattr(H, "_carries", lambda world, c, o: True)
    monkeypatch.setattr("systems.room_assignment.room_at", lambda world, x, y: "h2:bedroom_1")
    monkeypatch.setattr(H, "_room_label", lambda world, r: "bedroom")
    moved = []
    monkeypatch.setattr("systems.action_router._route_move", lambda c, world, act: moved.append(act["target"]))
    assert H._yell(a, w, random.Random(1))
    assert "Pamela" in a["speech_log"][-1]["utterance"] and a["current_speech"]["volume"] == "high"
    assert "bedroom" in b["current_speech"]["utterance"]
    assert a["last_seen"]["b"]["heard"] and a["last_seen"]["b"]["tick"] == 200
    assert moved == ["b"] and "_house_search" not in a


def test_asleep_doesnt_answer(monkeypatch):
    w, a, b = _setup()
    b["activity"] = {"type": "sleep"}
    a["_house_search"] = {"target": "b", "rooms": [], "visited": [], "started": 200, "last_yell": 0}
    monkeypatch.setattr(H, "_carries", lambda world, c, o: True)
    assert not H._yell(a, w, random.Random(1)) and "current_speech" not in b


def test_not_found_marks_searched(monkeypatch):
    w, a, b = _setup()
    monkeypatch.setattr("brain.cognition_scheduler.wake_character", lambda *a, **k: None)
    a["_house_search"] = {"target": "b", "rooms": [], "visited": [], "started": 200, "last_yell": 0}
    H._give_up(a, w)
    assert a["last_seen"]["b"]["searched_tick"] == 200 and not H.should_search(a, w, "b")
    assert "not here" in a["cognition"]["staged_knowledge"][-1]


def test_not_found_then_calls(monkeypatch):
    w, a, b = _setup()
    monkeypatch.setattr("brain.cognition_scheduler.wake_character", lambda *a, **k: None)
    sent = []
    monkeypatch.setattr("systems.reach_out.reach_out", lambda c, o, world, medium, why="": sent.append((o["id"], medium)) or True)
    a["_house_search"] = {"target": "b", "rooms": [], "visited": [], "started": 200, "last_yell": 0}
    H._give_up(a, w)
    assert sent and sent[0][0] == "b" and ("called" in a["cognition"]["staged_knowledge"][-1]
                                           or "texted" in a["cognition"]["staged_knowledge"][-1])


def test_an_answer_means_no_new_search():
    w, a, b = _setup()
    a["last_seen"]["b"] = {"room_id": "h2:restroom_2", "building_id": "h2", "x": 6, "y": 6, "tick": 190, "heard": True}
    assert not H.should_search(a, w, "b")                     # they just answered: she knows where
    w["tick"] = 190 + H.HEARD_VALID_S + 1
    assert H.should_search(a, w, "b")                         # a long while later: look again


def test_answerer_knows_where_and_no_counter_search(monkeypatch):
    w, a, b = _setup()
    a["_house_search"] = {"target": "b", "rooms": ["h2:bedroom_1"], "visited": [], "started": 200, "last_yell": 0}
    b["last_seen"] = {"a": {"room_id": "h2:kitchen", "building_id": "h2", "x": 1, "y": 1, "tick": 100}}
    b["perception"] = {"visible_people": []}
    b["household_id"] = "hh"
    assert not H.should_search(b, w, "a")                     # she's looking for him: he answers, no second search
    monkeypatch.setattr(H, "_carries", lambda world, c, o: True)
    monkeypatch.setattr("systems.room_assignment.room_at", lambda world, x, y: "h2:kitchen")
    monkeypatch.setattr(H, "_room_label", lambda world, r: "kitchen")
    monkeypatch.setattr("systems.action_router._route_move", lambda c, world, act: None)
    waited = []
    monkeypatch.setattr("systems.action_router._route_wait", lambda c, world, act: waited.append(act) or c.update(activity={"type": "wait"}))
    assert H._yell(a, w)
    assert b["last_seen"]["a"]["heard"] and waited and waited[0]["waiting_for"]["ref"] == "a"
    assert H.looking_for(a, w, "b")                           # she was looking for him: "There you are!"
