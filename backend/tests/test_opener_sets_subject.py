"""What the initiator actually opened with sets the written conversation's subject and their aim; their other agenda
waits."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import llm.talk_script as T


def _stub(monkeypatch):
    monkeypatch.setattr(T, "person", lambda c, w, o: [c["name"], f"On their mind: {c['name']}'s homework routine"])
    monkeypatch.setattr(T, "_plans", lambda w, a, b, m="in_person": {
        "a_plan": {"intention": "flirt", "wants": "closeness", "subject": "the French book", "moves": ["joke"]},
        "b_plan": {"intention": "catch_up", "wants": "news", "moves": ["follow_up"]},
        "topic": {"id": "hobbies", "label": "Hobbies", "subject": "the French book"}, "moves_list": ["joke"]})
    monkeypatch.setattr(T, "_act", lambda c, o, w, replying_to=None: ("flirt", "flirt with them") if not replying_to
                        else ("answer", "answer them"))
    monkeypatch.setattr(T, "_feelings", lambda *a, **k: "close")
    monkeypatch.setattr(T, "_history", lambda *a, **k: [])
    monkeypatch.setattr(T, "_roles", lambda *a: None)
    monkeypatch.setattr(T, "_make_believe", lambda a, b: [])


def test_opener_drives_the_prompt(monkeypatch):
    _stub(monkeypatch)
    a, b = {"id": "p", "name": "Patrick Moore"}, {"id": "m", "name": "Margaret Moore"}
    opener = "I'm still trying to process what's going on with Anthony and the garden."
    req = T.build_request({}, a, b, "in_person", opener=opener, ack="Mm-hm? What's going on?",
                          opener_act="complaint", opener_topic="Anthony and the garden")
    p = T._prompt(req)
    assert "What it's about: what Patrick opened with" in p and "(Anthony and the garden)" in p
    assert "On their mind: Patrick Moore's homework routine" not in p
    assert "On their mind: Margaret Moore's homework routine" in p             # the listener keeps hers
    assert "What else Patrick wants from this later, only once what they opened with has been dealt with" in p
    assert "What Patrick is going for" not in p and req["act"] != "flirt"
    assert "the French book" not in p.split("What it's about:")[1].split(".")[0]


def test_no_opener_unchanged(monkeypatch):
    _stub(monkeypatch)
    a, b = {"id": "p", "name": "Patrick Moore"}, {"id": "m", "name": "Margaret Moore"}
    p = T._prompt(T.build_request({}, a, b, "in_person"))
    assert "What it's about: the French book" in p and "What Patrick is going for: flirt" in p
