"""Jokes now and then in a good mood (the user, 2026-12-15). Run: python -m pytest -q tests/test_humour.py"""
import os
import random
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from llm.talk_script import _humour as real                          # noqa: E402


def test_humour():
    def _humour(c, rng=None):                                 # the second time at the latest, for somebody funny
        return real({**c, "_building": c.get("_building") or {"jokes": 0.5}}, rng)
    happy = {"emotion": "happy", "mood": {"polarity": "positive"}, "age": 50, "stress": 10, "traits": ["funny"]}
    assert "dad jokes" in _humour(happy, random.Random(1))
    kid = dict(happy, age=7)
    assert "kid's jokes" in _humour(kid, random.Random(1))
    sad = {"emotion": "sad", "mood": {"polarity": "negative"}, "age": 30}
    assert _humour(sad, random.Random(1)) == ""
    stressed = dict(happy, stress=70)
    assert _humour(stressed, random.Random(1)) == ""
    plain = {"emotion": "content", "age": 30, "traits": []}
    n = sum(1 for i in range(200) if real(plain, random.Random(i)))
    assert 60 < n < 120                                      # now and then, not every time
