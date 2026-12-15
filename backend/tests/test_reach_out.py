"""Wanting to talk to someone who isn't here: call or text (the user, 2026-12-15). Run: python -m pytest -q tests/test_reach_out.py"""
import os
import random
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import systems.reach_out as R                              # noqa: E402


def _pair():
    a = {"id": "a", "name": "Rachel", "building_id": "h2", "x": 1, "y": 1,
         "social_intentions": [{"intention": "share_excitement", "target_id": "b", "strength": 0.8, "reason": "news"}],
         "active_intentions": []}
    b = {"id": "b", "name": "Rebecca", "building_id": "h3", "x": 9, "y": 1}
    return a, b


def test_apart():
    a, b = _pair()
    assert R.apart(a, b)
    b["building_id"] = "h2"
    assert not R.apart(a, b)
    b["off_grid"] = True
    assert R.apart(a, b)


def test_reasons_strong_only():
    a, b = _pair()
    a["social_intentions"].append({"intention": "gossip", "target_id": "c", "strength": 0.3})
    a["active_intentions"].append({"type": "call_person", "target_id": "d", "priority": 55})
    got = [r[0] for r in R.reasons(a, {})]
    assert set(got) == {"b", "d"}
    assert "c" not in got


def test_text_when_at_work_or_late(monkeypatch=None):
    a, b = _pair()
    w = {"calendar": {"hour": 14, "minute": 0}}
    b.update(off_grid=True, off_grid_reason="work")
    assert R.medium_for(a, b, w, 0.8, random.Random(1)) == "text"
    b.update(off_grid=False)
    w["calendar"]["hour"] = 23
    assert R.medium_for(a, b, w, 0.7, random.Random(1)) == "text"
    assert R.medium_for(a, b, w, 0.9, random.Random(3)) in ("call", "text")


def test_reaches_out_once_then_waits():
    a, b = _pair()
    w = {"tick": 10_000, "calendar": {"hour": 14, "minute": 0}, "characters": {"a": a, "b": b}}
    sent = []
    R.reach_out = lambda c, o, world, medium, why="": (sent.append((o["id"], medium)),
                                                       c.setdefault("_reached_out", {}).update(
                                                           {o["id"]: world["tick"], "_last": world["tick"]}))[0] is None
    got = None
    for i in range(40):
        got = got or R.maybe_reach_out(a, w, random.Random(i))
    assert got and got[0] == "b" and len(sent) == 1         # one an hour at most
    a["activity"] = {"type": "sleep"}
    w["tick"] += 4 * 3600
    assert R.maybe_reach_out(a, w, random.Random(0)) is None # asleep
