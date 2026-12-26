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


def test_a_label_that_is_not_about_the_opener_is_left_out(monkeypatch):
    """Live 2026-12-26: a talk opened about gardening was handed to the writer as "Baked Fish and Vegetables"."""
    _stub(monkeypatch)
    a, b = {"id": "r", "name": "Rebecca Carter"}, {"id": "p", "name": "Patrick Moore"}
    p = T._prompt(T.build_request({}, a, b, "in_person", ack="Hm?", opener_topic="Baked Fish and Vegetables (plate)",
                                  opener="Patrick, I'm impressed by your efforts with the garden."))
    assert "Baked Fish" not in p and "What it's about: what Rebecca opened with" in p
    ra, da = "Rachel Martinez", "Daniel Martinez"
    for label, opener, fits in (
            ("Rachel's tardiness to work", "Hey Rachel, I think we can make it work.", False),
            ("a novel they couldn't put down", "Hey Mom, can we talk about something that's been on my mind lately?", False),
            ("community garden project meeting", "Hey Daniel, I was thinking about the community garden project", True),
            ("Household Chores", "Whose turn is it to do the chores?", True), (None, "Hi.", False)):
        assert T._topic_fits(label, opener, (ra, da)) is fits, (label, opener)


def test_a_script_does_not_stop_on_a_question():
    L = lambda *t: [{"speaker": "a", "line": x} for x in t]
    assert [x["line"] for x in T._drop_hanging(L("Hi.", "Hey.", "Pizza?"))] == ["Hi.", "Hey."]
    assert len(T._drop_hanging(L("Hi.", "Pizza?"))) == 2                      # too short to cut
    assert len(T._drop_hanging(L("Hi.", "Pizza?", "Sure."))) == 3
