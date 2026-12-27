"""Feeling bad for long needs stress that has stayed high, and lifts once what brought it on has passed (systems/states.py)."""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from brain import emotion as E
from systems import states as ST

_DEFS = json.load(open(os.path.join(os.path.dirname(__file__), "..", "..", "simulations", "default", "definitions.json")))
MOODS = _DEFS["mood_templates"]
UNMET = {k: {"frustration": 0.9} for k in ("exercise", "creative", "nature", "learning")}


class Clock:
    def __init__(self):
        self.t = 1_000_000.0


def _world(clock, monkeypatch):
    import core.clock as CC
    monkeypatch.setattr(CC, "now_ts", lambda w: clock.t)
    import brain.agent_wake as AW
    monkeypatch.setattr(AW, "wake_at", lambda *a, **k: None)
    return {"tick": 1, "definitions": {"mood_templates": MOODS}, "characters": {}}


def _c(stress):
    return {"id": "a", "stress": stress, "emotional_temperature": 30, "lt_needs": dict(UNMET), "body": {}}


def _live(c, w, clock, hours):
    for _ in range(int(hours * 2)):
        clock.t += 1800
        w["tick"] += 1800
        E.update_emotion(c, w)
        ST.update(c, w)


def test_a_spike_does_not_make_anyone_depressed_or_anxious(monkeypatch):
    clock = Clock()
    w = _world(clock, monkeypatch)
    c = _c(5)
    _live(c, w, clock, 1)
    c["stress"] = 80
    _live(c, w, clock, 0.5)
    assert not {"depressed", "anxious"} & set(c["states"])


def test_stress_that_stays_makes_them_anxious_not_depressed_on_its_own(monkeypatch):
    clock = Clock()
    w = _world(clock, monkeypatch)
    c = _c(80)
    _live(c, w, clock, 20)
    assert "anxious" in c["states"] and "depressed" not in c["states"]
    c["self_pity"] = {"level": 80, "log": []}
    _live(c, w, clock, 0.5)
    assert "depressed" in c["states"] and c["mood"]["id"] == "depressed"
    c["stress"], c["self_pity"]["level"] = 5, 10
    _live(c, w, clock, 24)
    assert not {"depressed", "sad", "anxious"} & set(c["states"]) and c["emotion"] != "sad"
