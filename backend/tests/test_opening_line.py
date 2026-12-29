"""Nobody starts a conversation by putting it off (the user, 2026-12-29). Run: python -m pytest -q tests/test_opening_line.py"""
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from systems.opening_line import starting, tidy   # noqa: E402

AMARA = ("Julian, can I ask you something? I've been trying to cook dinner, but I keep getting distracted thinking about our issues. "
         "Can we please talk about this later when I'm not trying to focus on cooking?")


def test_amara():
    assert tidy(AMARA) == "Julian, can I ask you something? I've been trying to cook dinner, but I keep getting distracted thinking about our issues."


@pytest.mark.parametrize("line", [
    "Can we talk about this later?", "Julian, can we please do this later?", "Hey, not now.", "I can\u2019t talk about this right now.",
    "Julian, can I ask you something? Let's discuss it another time.", "Can it wait?", "I don't have time for this right now, Julian."])
def test_nothing_but_putting_it_off(line):
    assert tidy(line) is None


@pytest.mark.parametrize("line", [
    "Can we talk tonight after dinner?", "The sink is leaking again. Can we talk about it tonight?", "See you later!", "Do you want to play later?",
    "I'm sorry I snapped at you. I can't stop thinking about it now.", "Can we talk about the budget tomorrow, when the kids are at school?",
    "Dinner's ready!", "It's not now or never.", "Are you done with that?", "Can you do this for me now?", "Can we do this together?", "What time will you be home later?"])
def test_ordinary_openings_stay(line):
    assert tidy(line) == line


def test_an_answer_may_put_it_off():
    conv = {"active": True, "participants": ["a", "b"], "medium": "in_person", "history": [{"speaker": "b", "utterance": "We need to talk."}]}
    w = {"conversations": {"x": conv}}
    assert not starting(w, "a", "b") and starting(w, "a", "b", "call") and starting({}, "a", "b")
    conv["active"] = False
    assert starting(w, "a", "b")
