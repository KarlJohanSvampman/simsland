"""Nobody is "socializing" without a conversation, and what was said last is what they go by next.
Run: python -m pytest -q tests/test_talk_means_talking.py"""
import os
import sys

os.environ["COGNITION_MODE"] = "local"
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import pytest                                                  # noqa: E402

from llm import talk_script as LT                              # noqa: E402
from systems import action_router as AR, activities as ACT, talk_scripts as T   # noqa: E402


@pytest.fixture
def pair(monkeypatch):
    woken = []
    monkeypatch.setattr("brain.cognition_scheduler.wake_character", lambda c, w, why, data=None, **k: woken.append((c["id"], why, data)))
    p = lambda i, n: {"id": i, "name": n, "x": 5, "y": 5, "building_id": "h", "household_id": "b", "relationships": {}, "age": 40}   # noqa: E731
    m, e = p("m", "Marcus Bennett"), p("e", "Elena Bennett")
    w = {"tick": 1000, "characters": {"m": m, "e": e}, "conversations": {}, "talk_scripts": {}, "definitions": {}, "props": [], "buildings": [],
         "households": {"b": {"id": "b", "members": ["m", "e"]}}}
    return w, m, e, woken


def _socialize(w, c):
    AR.route_action(c, w, {"type": "socialize", "target": "e"}, None, definitions={}, available_actions={})


def test_just_said_goodbye_no_second_socializing(pair):
    w, m, _, woken = pair
    w["_talk_recent"] = {"e|m": 995}
    _socialize(w, m)
    assert not m.get("activity") and "only just finished talking" in woken[-1][2]["line"]


def test_no_conversation_no_activity(pair):
    w, m, *_ = pair
    _socialize(w, m)
    assert not m.get("activity")


def test_while_they_talk_they_are_busy_talking(pair):
    w, m, *_ = pair
    w["talk_scripts"]["c"] = {"conv_id": "c", "participants": ["m", "e"], "medium": "in_person", "status": "writing"}
    _socialize(w, m)
    act = m["activity"]
    assert act["type"] == "socialize"
    _socialize(w, m)
    assert m["activity"] is act                                # not started over in the middle


def test_left_standing_it_ends_within_a_minute(pair):
    w, m, *_ , woken = pair
    m["activity"] = {"type": "socialize", "phase": "using", "phase_started_tick": 1000, "duration": 900, "target_id": "e", "state": {}}
    ACT.execute_activity(m, w, m["activity"])
    assert m["activity"]
    w["tick"] += ACT.TALKLESS_S
    ACT.execute_activity(m, w, m["activity"])
    assert not m.get("activity") and woken[-1][1] == "activity_finished"


def test_what_they_said_last_is_what_they_do_next(pair):
    w, m, e, _ = pair
    T._after_it({"history": [{"speaker": "m", "utterance": "I'll go and fix the fence."}, {"speaker": "e", "utterance": "Okay, I'll clean up in here."}]},
                {"a": "m", "b": "e"}, w["characters"])
    assert "fix the fence" in m["cognition"]["staged_knowledge"][-1] and "clean up in here" in e["cognition"]["staged_knowledge"][-1]


def test_the_writer_knows_the_time_and_who_is_out(pair):
    w, m, e, _ = pair
    w["calendar"] = {"hour": 14, "minute": 38, "weekday": "Thursday"}
    w["characters"]["t"] = {"id": "t", "name": "Theo Bennett", "off_grid": True, "off_grid_reason": "school"}
    w["households"]["b"]["members"].append("t")
    assert LT._now(w, m, e) == "It is Thursday, 14:38, afternoon. Not home now: Theo (at school)."
