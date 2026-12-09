"""A long negative mood needs stress that has stayed high, and lifts once what brought it on has passed."""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from brain import emotion as E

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


def test_spike_does_not_make_depressed(monkeypatch):
    clock = Clock()
    w = _world(clock, monkeypatch)
    c = _c(5)
    E.update_emotion(c, w)
    c["stress"] = 80                                   # a sudden spike
    clock.t += 600
    E.update_emotion(c, w)
    assert (c.get("mood") or {}).get("id") != "depressed"


def test_sustained_stress_does(monkeypatch):
    clock = Clock()
    w = _world(clock, monkeypatch)
    c = _c(80)
    for _ in range(40):
        clock.t += 1800
        c.pop("_mood_cooldown_until_ts", None)
        if (c.get("mood") or {}).get("id") != "depressed":
            c["mood"] = None
        E.update_emotion(c, w)
    assert (c.get("mood") or {}).get("id") == "depressed"


def test_depressed_lifts_when_stress_gone(monkeypatch):
    clock = Clock()
    w = _world(clock, monkeypatch)
    c = _c(5)
    c["_stress_slow"], c["_stress_slow_ts"] = 5, clock.t
    c["mood"] = {"id": "depressed", "polarity": "negative", "behavior_flags": ["depressed"], "started_ts": clock.t,
                 "expires_ts": clock.t + 86400, "emotional_temperature_range": [15, 45]}
    clock.t += 3600
    E.update_emotion(c, w)
    assert c["mood"] and c["emotion"] == "sad"         # too soon to lift
    clock.t += 3 * 3600
    E.update_emotion(c, w)
    assert c["mood"] is None or c["mood"].get("id") != "depressed"
