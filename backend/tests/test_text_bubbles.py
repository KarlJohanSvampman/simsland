"""A text shows above whoever sends it, and nobody around hears it. Run: python -m pytest -q tests/test_text_bubbles.py"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import pytest                                                  # noqa: E402

from brain import perception as P                              # noqa: E402
from systems import talk_scripts as T                          # noqa: E402


def _w():
    c = lambda i, x: {"id": i, "name": i.title(), "x": x, "y": 0, "building_id": None, "relationships": {}}   # noqa: E731
    return {"tick": 100, "characters": {"ann": c("ann", 0), "bob": c("bob", 1), "far": c("far", 60)}, "buildings": [], "props": [], "households": {}}


@pytest.mark.parametrize("medium,heard", [("in_person", True), ("call", True), ("text", False), ("email", False)])
def test_only_what_is_said_aloud_is_heard(medium, heard):
    w = _w()
    w["characters"]["ann"]["current_speech"] = {"utterance": "Meet me at six", "medium": medium, "volume": "medium", "expires_at_tick": 120}
    assert any(x.get("source_id") == "ann" for x in P.perceive_audio(w["characters"]["bob"], w)) is heard


def _said(monkeypatch, medium, before=None):
    w = _w()
    ann = w["characters"]["ann"]
    ann["current_speech"] = before
    monkeypatch.setattr("brain.conversations.add_message", lambda *a, **k: None)
    monkeypatch.setattr("core.event_bus.emit", lambda *a, **k: None)
    T.say(w, {"medium": medium, "conv_id": "c", "participants": ["ann", "far"], "total": None}, {"text": "On my way", "act": "inform"},
          {"id": "c", "history": []}, ann, w["characters"]["far"])
    return ann["current_speech"]


def test_a_text_shows_as_a_text(monkeypatch):
    sp = _said(monkeypatch, "text")
    assert sp["utterance"] == "On my way" and sp["medium"] == "text" and "volume" not in sp


def test_but_not_over_something_being_said(monkeypatch):
    aloud = {"utterance": "Dinner!", "medium": "in_person", "expires_at_tick": 110}
    assert _said(monkeypatch, "text", aloud)["utterance"] == "Dinner!"
