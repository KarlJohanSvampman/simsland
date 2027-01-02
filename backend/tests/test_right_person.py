"""Words go to the person they are for; nobody asks someone in front of them where they are; labels are never spoken.
Run: python -m pytest -q tests/test_right_person.py"""
import os
import sys

os.environ["COGNITION_MODE"] = "local"
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import pytest                                                  # noqa: E402

from brain import agent_loop as AL                             # noqa: E402
from llm import talk_script as LT                              # noqa: E402
from systems import action_router as AR, opening_line as O     # noqa: E402
from systems.text_clean import without_labels                  # noqa: E402

HERE = "Theo! Where are you? You're supposed to be here by now!"


@pytest.fixture
def home():
    p = lambda i, n, h="b": {"id": i, "name": n, "household_id": h, "relationships": {}, "age": 40, "x": 1, "y": 1, "building_id": "h"}   # noqa: E731
    cs = {i: p(i, n) for i, n in (("e", "Elena Bennett"), ("m", "Marcus Bennett"), ("n", "Nora Bennett"), ("t", "Theo Bennett"))}
    cs = {"x": p("x", "Marcus Stone", "z"), **cs}
    cs["e"]["perception"] = {"visible_people": [{"id": "n", "visibility": 1}, {"id": "t", "visibility": 1}]}
    return {"tick": 1000, "characters": cs, "conversations": {}, "households": {"b": {"id": "b", "members": ["e", "m", "n", "t"]}}}


def _said_to(w, text, target):
    s = {"utterance": text, "target": target}
    AL._direct_speech(w["characters"]["e"], w, s)
    return s


def test_marcus_is_not_nora(home):
    s = _said_to(home, "Marcus! You're supposed to be in bed, not out here arguing with me! We need to talk about us!", "n")
    assert s["target"] == "m" and s["mode"] == "remark"          # their own Marcus, and he isn't here
    assert "Marcus isn't here" in home["characters"]["e"]["cognition"]["staged_knowledge"][0]


def test_theo_is_here_and_gets_it(home):
    s = _said_to(home, "Theo! You agreed to finish your task, and you didn't!", "n")
    assert s["target"] == "t" and "mode" not in s
    assert _said_to(home, "Could you come and help me, Theo?", "n")["target"] == "t"


def test_talking_about_someone_is_not_talking_to_them(home):
    for line in ("Marcus isn't home yet.", "I need to tell you about Marcus.", "Have you seen Theo anywhere?", "Nora, where's Marcus?"):
        assert _said_to(home, line, "n")["target"] == "n", line


@pytest.mark.parametrize("line, left", [
    (HERE, None), ("Theo? Where are you?", None), ("Come here!", None),
    ("Theo! Where are you? Dinner's getting cold.", "Theo! Dinner's getting cold."),
    ("Where are you going?", "Where are you going?"), ("Where have you been all day?", "Where have you been all day?"),
    ("Where are you with your homework?", "Where are you with your homework?"),
    ("You should be home by ten tonight.", "You should be home by ten tonight."),
    ("You were supposed to be home hours ago!", "You were supposed to be home hours ago!"),
])
def test_to_someone_in_front_of_them(line, left):
    assert O.they_are_here(line) == left


def test_nothing_said_and_the_ai_is_asked_what_they_want(home, monkeypatch):
    woken = []
    monkeypatch.setattr("brain.cognition_scheduler.wake_character", lambda c, w, why, data=None, **k: woken.append((why, data)))
    e = home["characters"]["e"]
    AR.apply_speech(e, home, {"utterance": HERE, "target": "t", "speech_act": "declare"})
    assert not e.get("current_speech") and "right here in front of you" in woken[-1][1]["line"]


@pytest.mark.parametrize("raw, said", [
    ('Elena: "Theo! Dinner!"', '"Theo! Dinner!"'), ("Escalate|challenge: You don't know?", "You don't know?"),
    ("inquiry/choices I need to know why", "I need to know why"), ("And/or we could go", "And/or we could go"),
    ("Theo: he's the one", "Theo: he's the one"), ("Here's the thing: no", "Here's the thing: no"),
])
def test_labels_in_front(raw, said):
    assert without_labels(raw, "Elena Bennett") == said


REQ = {"a_name": "Elena Bennett", "b_name": "Theo Bennett", "parent": "a", "lines": [2, 8], "medium": "in_person", "opener": HERE, "ack": "I'm here. Why?"}


def test_labels_in_a_written_talk():
    x = LT.parse(REQ, "Elena Bennett: Escalate|challenge: You don't know?")[0]
    assert (x["line"], x["move"]) == ("You don't know?", "escalate")


def test_a_talk_in_circles_is_written_again(monkeypatch):
    text = "Elena: You're late. Again.\nTheo: You said I was supposed to be here by now.\nElena: You're always late."
    monkeypatch.setattr(LT, "run_llm_call", lambda co, **k: (co.close(), text)[1])
    assert LT.write(dict(REQ, attempt=0)) is None
    assert [x["line"] for x in LT.write(dict(REQ, attempt=2))] == ["You're late. Again."]
    fine = [{"speaker": "a", "line": x} for x in ("Did you finish your homework?", "Most of it. The maths is hard.", "Bring it here, we'll do the maths together.")]
    assert LT.goes_round({}, fine) is None
