"""How something said lands comes from the two of them, not dice (the user, 2026-12-29). Run: python -m pytest -q tests/test_words_land.py"""
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from systems.contested_checks import WORDS, resolve_check      # noqa: E402

A = {"id": "a", "stress": 20}


def lands(act, rel=None, mind=None, traits=(), by=A):
    b = {"id": "b", "traits": list(traits), "relationships": {"a": rel or {}}, "states": {}}
    if mind:
        b["mood"] = {"id": mind}
    got = {resolve_check(act, by, b)["success"] for _ in range(30)}
    assert len(got) == 1, "always the same"
    return got.pop()


def test_ordinary_people():
    assert lands("compliment") and lands("joke") and lands("make_argument") and lands("threaten")
    assert not lands("flirt") and not lands("guilt_trip")
    assert lands("flirt", {"attraction": 40}) and lands("guilt_trip", {"friendship": 60})


def test_who_they_are_to_each_other_mood_and_nature():
    for act in ("compliment", "joke", "make_argument"):
        assert not lands(act, {"hostility": 70})
    assert not lands("joke", mind="sad") and lands("joke", {"friendship": 80}, mind="sad")
    assert not lands("make_argument", traits=["stubborn"]) and lands("make_argument", {"trust": 80}, traits=["stubborn"])
    assert not lands("compliment", traits=["suspicious"], by={"id": "a", "stress": 40}) and not lands("threaten", traits=["confident"])


@pytest.mark.parametrize("act", sorted(WORDS))
def test_nobody_there(act):
    assert resolve_check(act, A)["opposed"] is False
