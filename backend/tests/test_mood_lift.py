"""Feeling bad for long needs stress that has stayed high, and lifts once what brought it on has passed (systems/states.py)."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from systems import states as ST

UNMET = {k: {"frustration": 0.9} for k in ("exercise", "creative", "nature", "learning")}


def _c(stress):
    return {"id": "a", "stress": stress, "lt_needs": dict(UNMET), "body": {}}


def _live(c, w, hours):
    for _ in range(int(hours * 60)):
        w["tick"] += 60
        ST.update(c, w)


def test_a_spike_does_not_make_anyone_depressed_or_anxious():
    w = {"tick": 1, "characters": {}}
    c = _c(5)
    _live(c, w, 1)
    c["stress"] = 80
    _live(c, w, 0.5)
    assert not {"depressed", "anxious"} & set(c["states"])


def test_stress_that_stays_makes_them_anxious_not_depressed_on_its_own():
    w = {"tick": 1, "characters": {}}
    c = _c(80)
    _live(c, w, 20)
    assert "anxious" in c["states"] and "depressed" not in c["states"]
    c["self_pity"] = {"level": 80, "log": []}
    _live(c, w, 0.5)
    assert "depressed" in c["states"] and c["mood"]["id"] == "depressed"
    c["stress"], c["self_pity"]["level"] = 5, 10
    _live(c, w, 24)
    assert not {"depressed", "sad", "anxious"} & set(c["states"]) and ST.mind(c) != "sad"
