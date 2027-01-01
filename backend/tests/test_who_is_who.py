"""Labels are never spoken, a parent never calls their own child "Dad", a thinking model doesn't think aloud, and the clock keeps up.
Run: python -m pytest -q tests/test_who_is_who.py"""
import os
import sys
import time

os.environ["COGNITION_MODE"] = "local"
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import pytest                                                  # noqa: E402

from llm import talk_script as LT                              # noqa: E402

REQ = {"a_name": "Marcus Bennett", "b_name": "Theo Bennett", "parent": "a", "lines": [2, 6], "medium": "in_person"}


@pytest.mark.parametrize("raw, said", [
    ("for real, Dad. I'm just gettin' a snack. Answer | empathize", "for real, Dad. I'm just gettin' a snack."),
    ("You need to clean it up [complain, challenge].", "You need to clean it up"),
    ("\"Fine, I'll do it.\" [agree|acknowledge]", "Fine, I'll do it."),
    ("Okay. (agree | relate)", "Okay."),
    ("It's what I call a real answer, no question", "It's what I call a real answer, no question"),
    ("Meet me at six [the usual place]", "Meet me at six [the usual place]"),
])
def test_labels_are_not_spoken(raw, said):
    assert LT.parse(REQ, "Theo Bennett: " + raw)[0]["line"] == said


def test_labels_after_the_line_still_count():
    x = LT.parse(REQ, "Theo: Come on, move over. Request | follow_up")[0]
    assert (x["act"], x["move"]) == ("request", "follow_up")


@pytest.mark.parametrize("who, line, wrong", [
    ("a", "Dad, I'm worried you've had a drink too many", True), ("a", "Hey Dad, got a minute?", True), ("a", "I'm starving, Dad.", True),
    ("b", "Dad, I'm hungry", False), ("a", "Your mom, me and Dad's old car", False), ("a", "Go and ask your mom.", False),
    ("a", "Because I'm your dad.", False),
])
def test_parent_never_says_dad_to_their_child(who, line, wrong):
    assert (LT.mixed_up(REQ, [{"speaker": who, "line": line}]) is not None) == wrong


def test_mixed_up_talk_is_written_again(monkeypatch):
    text = "Marcus: Where were you?\nTheo: Out.\nMarcus: Dad, I'm starving.\nTheo: For real."
    monkeypatch.setattr(LT, "run_llm_call", lambda co, **k: (co.close(), text)[1])
    assert LT.write(dict(REQ, attempt=0)) is None
    assert [x["line"] for x in LT.write(dict(REQ, attempt=2))] == ["Where were you?", "Out."]


def test_the_writer_is_told_who_is_the_parent():
    kid = {"id": "t", "name": "Theo Bennett", "age": 16, "age_group": "teen", "sex": "male", "relationships": {"m": {"kinship": "child"}}}
    dad = {"id": "m", "name": "Marcus Bennett", "age": 41, "age_group": "adult", "sex": "male", "relationships": {"t": {"kinship": "parent"}}}
    w = {"tick": 1, "characters": {"t": kid, "m": dad}, "definitions": {}}
    assert any("calls them 'Theo', never 'Dad'" in x for x in LT.person(dad, w, kid))
    assert not any("never 'Dad'" in x for x in LT.person(kid, w, dad))
    assert LT.is_parent_of(w, dad, kid) and not LT.is_parent_of(w, kid, dad)


def test_thinking_is_off_for_ollama_unless_asked(monkeypatch):
    from llm import provider as P
    monkeypatch.setattr(P, "config", lambda: {"default": "q", "profiles": {"q": {"model": "qwen3:8b"}, "t": {"model": "qwen3:8b", "think": True}}})
    assert P.chat_request([], profile="q")[1]["think"] is False and P.chat_request([], profile="t")[1]["think"] is True


def test_the_clock_catches_up():
    from core.real_clock import keep_up
    w = {"sim_time": time.time() - 1700, "time_scale": 1, "characters": {}}
    keep_up(w)
    assert 1685 < time.time() - w["sim_time"] < 1695
    for _ in range(300):
        keep_up(w)
    assert abs(time.time() - w["sim_time"]) < 6
    for other in ({"time_scale": 4}, {"director_stop": {"active": True}}, {"clock_offset_s": -1700.0}):
        w = {"sim_time": time.time() - 1700, "time_scale": 1, "characters": {}, **other}
        keep_up(w)
        assert time.time() - w["sim_time"] > 1699
    w = {"sim_time": time.time() - 9000, "time_scale": 1, "characters": {}}
    keep_up(w)
    assert abs(time.time() - w["sim_time"]) < 2


def test_a_clock_that_is_ahead_slows_down_and_never_steps_back():
    from core.real_clock import keep_up
    w = {"sim_time": time.time() + 30, "time_scale": 1, "characters": {}}
    for _ in range(200):
        at = w["sim_time"]
        keep_up(w)
        w["sim_time"] += 0.5 if w["sim_time"] < at else 0      # what is left of the tick's second, with real time standing still
        assert w["sim_time"] >= at
    w = {"sim_time": time.time() + 30, "time_scale": 1, "characters": {}}
    keep_up(w)
    assert 29.3 < w["sim_time"] - time.time() < 29.6
