"""An opener, the listener's list, and what comes of it (systems/action_router.py::apply_speech). Run: python -m pytest -q tests/test_topic_flow.py"""
import os
import sys

os.environ["COGNITION_MODE"] = "local"
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import pytest                                                  # noqa: E402

import sim_loop                                                # noqa: E402,F401
from test_self_pity import DEFS, wc                            # noqa: E402,F401
from systems import action_router as AR, bg_llm, conversation_interest as CI, incidental_speech, talk_scripts, topic_lists as TL  # noqa: E402


@pytest.fixture
def flow(wc, monkeypatch):
    w, c, r = wc
    w["definitions"].update({k: DEFS[k] for k in ("conversation_categories", "conversation_rules", "belief_templates")})
    r.update(x=c.get("x"), y=c.get("y"), building_id=c.get("building_id"), room_id=c.get("room_id"))
    for x in (c, r):
        x.update(topic_lists={}, excluded_topics={}, held_beliefs=[])
    told, said = [], []
    monkeypatch.setattr(CI, "_ask", lambda who, w_, prompt: told.append(prompt) or ("engage_briefly", "In my own words."))
    monkeypatch.setattr(incidental_speech, "fire_incidental", lambda who, kind, text, *a, **k: said.append((who["id"], kind, text)))
    monkeypatch.setattr(bg_llm, "submit", lambda *a, **k: True)
    monkeypatch.setattr("systems.conversation_reach.check_pair", lambda *a, **k: {"heard": True, "ok": True, "talking_range": True, "issues": [], "distance": 1, "rooms": [1, 1]})

    def go(topic, mine, theirs, suggests=False):
        w["conversations"] = {}
        w["talk_scripts"] = {}
        for a, b, L in ((c, r, mine), (r, c, theirs)):
            TL.of(a, b, w)
            a["topic_lists"][b["id"]]["topics"] = [TL._new(i, 0) for i in L]
        monkeypatch.setattr(TL.random, "random", lambda: 0.0 if suggests else 0.999)
        AR.apply_speech(c, w, {"target": r["id"], "utterance": "Heard that new band? They play in town.", "topic": topic, "speech_act": "declare"})
        conv = next(iter(w["conversations"].values()), None)
        return conv, told[-1] if told else "", said
    return w, c, r, go


def test_on_the_list(flow):
    w, c, r, go = flow
    conv, told, _ = go("art/music", ["art"], ["media", "art"])
    assert conv["talk"]["category"] == "art" and "favorite things" in told
    assert next(iter(w["talk_scripts"].values()))["engagement"] == "engage_fully"
    assert (c["relationships"][r["id"]]["standing"]["history"]) and r["relationships"][c["id"]]["standing"]["history"]


def test_not_on_the_list(flow):
    w, c, r, go = flow
    conv, told, said = go("art/music", ["art", "plans"], ["media"])
    assert conv is None and said == [(r["id"], "decline", "In my own words.")] and "Politely" in told
    assert [x["id"] for x in c["topic_lists"][r["id"]]["topics"]] == ["plans", "art"]
    assert not c.get("_rejections")                              # no to the topic, not to the person


def test_something_else_instead(flow):
    w, c, r, go = flow
    conv, told, _ = go("art/music", ["art", "plans"], ["plans", "media"], suggests=True)
    assert conv["talk"]["category"] == "plans" and conv["talk"]["raised_by"] == r["id"] and "suggest talking about this instead: plans" in told
    from llm.talk_script import _prompt
    e = next(iter(w["talk_scripts"].values()))
    text = _prompt(e["req"])
    assert "isn't interested in art" in text and e["ack"] == "In my own words." and "the next lines are about THAT" not in text


def test_the_prompt_offers_the_top_of_the_list(flow, monkeypatch):
    from systems import conversation_acts as CA
    w, c, r, _ = flow
    TL.of(c, r, w)
    c["topic_lists"][r["id"]]["topics"] = [TL._new(i, 0) for i in ("inquiry", "art")]
    monkeypatch.setattr(CA, "partners", lambda *_: [(r, "nearby")])
    monkeypatch.setattr(CA, "MIN_UNPROMPTED", -1)
    monkeypatch.setattr(TL, "needed", lambda *a: False)
    text = "\n".join(CA.prompt_lines(c, w))
    assert "asking about you" in text and "their_day" in text and "speech.topic" in text and c["_conv_acts"][r["id"]]["talk"] == "inquiry"
    s = {"target": r["id"], "topic": "inquiry/their_day"}
    assert CA.stamp_speech(c, s, w, r["id"]) == "inquiry" and s["topic"] == "inquiry/their_day"
    c["_topic_no"] = {r["id"]: w["tick"]}
    assert "asking about you" not in "\n".join(CA.prompt_lines(c, w))


def test_a_text_thread_doesnt_stand_in_the_way(flow):
    from systems import conversation_acts as CA
    w, c, r, go = flow
    w["conversations"] = {"t": {"id": "t", "active": True, "medium": "text", "participants": [c["id"], r["id"]], "history": []}}
    assert "need" in CA.pick(c, r, w)
    TL.of(r, c, w)
    r["topic_lists"][c["id"]]["topics"] = [TL._new("art", 0)]
    w["talk_scripts"] = {"t": {"conv_id": "t", "medium": "text", "participants": [c["id"], r["id"]], "a": c["id"], "b": r["id"], "status": "playing"}}
    AR.apply_speech(c, w, {"target": r["id"], "utterance": "Heard that new band?", "topic": "art/music", "speech_act": "declare"})
    assert any(e["medium"] == "in_person" for e in w["talk_scripts"].values())
