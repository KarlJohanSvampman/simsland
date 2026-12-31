"""When it boils over the AI decides what they do (systems/outburst.py); judging goes by what was said (llm/impressions.py).
Run: python -m pytest -q tests/test_outburst.py"""
import os
import sys

os.environ["COGNITION_MODE"] = "local"
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import pytest                                                  # noqa: E402

from test_self_pity import DEFS, wc                            # noqa: E402,F401
from llm import impressions as LI, outburst as LO              # noqa: E402
from systems import bg_llm, impressions as IM, impulse as I, outburst as O, states as ST   # noqa: E402

FULL = ("impression_templates", "event_templates", "meter_templates", "state_templates")


@pytest.fixture
def two(wc, monkeypatch):                                      # noqa: F811
    w, c, r = wc
    w["definitions"].update({k: DEFS[k] for k in FULL})
    w["characters"] = {"joseph": c, "robert": r}
    for x in (c, r):
        x.update(x=5, y=5, room_id="h:k", building_id="h", impulse_state={"anger_pressure": 0.0, "self_control": 0.5, "last_outburst_tick": -10**7})
    c["relationships"] = {"robert": {"resentment": 40, "familiarity": 90}}
    asked, answer = [], {}
    monkeypatch.setattr(bg_llm, "submit", lambda key, fn, p, cid: asked.append((key, p, cid)) or True)
    monkeypatch.setattr(bg_llm, "is_pending", lambda key: any(k == key for k, _, _ in asked))
    monkeypatch.setattr(bg_llm, "take", lambda key: (any(k == key for k, _, _ in asked), dict(answer) or None))
    monkeypatch.setattr("brain.agent_wake.wake", lambda *a, **k: None)
    monkeypatch.setattr("brain.agent_wake.wake_at", lambda *a, **k: None)
    monkeypatch.setattr("brain.cognition_scheduler.wake_character", lambda *a, **k: None)
    return w, c, r, asked, answer


def _boil(w, c):
    c["impulse_state"]["anger_pressure"] = 0.95
    c["impulse_state"].pop("_lazy_ts", None)
    I.tick_impulse_for(c, w)


def _kinds(c):
    return [g["event_type"] for g in c.get("grievances") or []]


def test_boiling_over_asks_the_ai_and_does_nothing_by_itself(two):
    w, c, r, asked, _ = two
    _boil(w, c)
    assert c["_boiling"]["about"] == "robert" and not _kinds(r) and not c.get("current_speech")
    O.service(w)
    p = asked[0][1]
    assert set(p["options"]) == set(O.OPTIONS) and p["near"][0]["name"] == "Robert"
    assert "hit: hit them" in LO.prompt(p) and "Robert" in LO.prompt(p)


def test_what_the_ai_says_is_what_happens(two):
    w, c, r, _, answer = two
    answer.update(does="shout", who="robert", says="I asked you three times to take the bins out!", why="I am sick of it.")
    _boil(w, c)
    O.service(w)
    O.service(w)
    assert c["current_speech"]["utterance"].startswith("I asked you three times") and not _kinds(r)
    assert c["impulse_state"]["anger_pressure"] < 0.5 and "_boiling" not in c
    assert r["_judging"][0]["how"] == "aimed"                  # how it lands is judged from what was said


def test_a_shove_is_a_shove_and_makes_nobody_furious_by_itself(two):
    w, c, r, _, answer = two
    answer.update(does="shove", who="robert", says=None, why="x")
    _boil(w, c)
    O.service(w)
    O.service(w)
    assert _kinds(r) == ["shoved"]
    ST.update(r, w)
    assert ST.mind(r) != "furious"


def test_no_answer_no_outburst(two):
    w, c, r, _, _ = two
    _boil(w, c)
    for _ in range(4):
        O.service(w)
    assert "_boiling" not in c and not _kinds(r) and not c.get("current_speech")
    I.tick_impulse_for(c, w)
    assert "_boiling" not in c                                 # not again at once


def test_a_small_child_only_ever_gets_words(two):
    w, c, r, asked, answer = two
    r["age"] = 8
    _boil(w, c)
    O.service(w)
    assert not {"hit", "shove", "threaten", "insult"} & set(asked[0][1]["options"])
    assert O.carry_out(c, w, {"does": "hit", "who": "robert", "says": "Stop it!", "why": ""}, {"now": "x", "anger": True, "about": "robert"}) == "shout"
    assert not _kinds(r)


def test_calmed_down_is_calmed_down(two):
    w, c, *_ = two
    c["states"], c["impulse_state"]["anger_pressure"] = {}, 0.9
    ST.update(c, w)
    assert ST.mind(c) == "furious"
    from systems.meters import add
    add(c, w, "anger", 20)
    c["impulse_state"]["anger_pressure"] = 0.01                # it flared up and passed before the next look
    ST.update(c, w)
    assert ST.mind(c) != "furious"


P = {"what": "Elena: Theo, did you feed the fish?\nTheo: You never do anything yourself, you're useless!", "them": {"name": "Elena"},
     "harsh": ["mean", "manipulative"], "choices": {"ordinary": "", "mean": "", "manipulative": "", "kindness": ""}}


@pytest.mark.parametrize("quote,ids", [
    ("Theo, did you feed the fish?", ["mean"]),                # said, so it is theirs to take badly
    ("she always tries to control me", ["ordinary"]),          # nobody said that
    ("You never do anything yourself, you're useless!", ["ordinary"]),   # that was Theo himself
    (None, ["ordinary"])])
def test_an_unkind_impression_needs_something_that_was_said(quote, ids):
    got = LI.fair(LI.clean({"impressions": ["mean"], "why": "I..."}, P["choices"]), {"shown_by": quote}, P)
    assert got["impressions"] == ids


def test_calling_a_name_is_nothing_to_judge_and_nothing_is_counted(two):
    w, c, r, *_ = two
    IM.heard(c, w, r, {"utterance": "Hello? Joseph?", "speech_act": "call_out", "tick": 1}, 1.0)
    assert not c.get("_to_judge")
    for _ in range(3):
        IM.apply(c, r, w, {"impressions": ["mean"], "why": "x"}, {"tick": 1, "how": "conversation", "of": "talk", "what": "", "conv": None})
    text = LI.prompt(IM.question(c, r, w, {"how": "conversation", "what": "Robert: Hi", "of": "talk"}))
    assert "times" not in text and "expect" not in text and "came across" not in text


def test_the_old_ones_are_tidied_once(two, monkeypatch):
    w, c, *_ = two
    aside = []
    monkeypatch.setattr(IM, "_keep_aside", aside.append)
    w.pop("_impressions_tidied", None)
    log = lambda how, of, ids: {"tick": 1, "how": how, "of": of, "ids": ids, "why": "x"}   # noqa: E731
    c["impressions"] = {"robert": {"expects": "more of the same", "log": [
        log("witnessed", 'heard Robert say: "Joseph?"', ["mean"]), log("witnessed", "saw Robert: read book", ["interesting"]),
        log("conversation", "talking with Robert", ["mean"]), log("witnessed", "overheard Robert and Ann", ["rude"])]}}
    c["memories"] = [{"text": 'I heard Robert say: "Joseph?". Robert came across as mean', "tags": ["impression"], "impressions": [{"ids": ["mean"]}]},
                     {"text": "I had soup", "tags": []}]
    assert IM.tidy(w) == 1 and IM.tidy(w) == 0
    assert [e["ids"][0] for e in c["impressions"]["robert"]["log"]] == ["interesting", "mean", "rude"] and "expects" not in c["impressions"]["robert"]
    assert [m["text"] for m in c["memories"]] == ["I had soup"]
    assert len(aside) == 1 and len(aside[0]["joseph"]["memories"]) == 1      # kept, so it can be put back


def test_a_threat_takes_words(two):
    w, c, r, *_ = two
    q = {"now": "x", "anger": True, "about": "robert"}
    assert O.carry_out(c, w, {"does": "threaten", "who": "robert", "says": None, "why": ""}, q) == "keep_it_in" and not _kinds(r)
    assert O.carry_out(c, w, {"does": "threaten", "who": "robert", "says": "Touch it again and see.", "why": ""}, q) == "threaten"
    assert _kinds(r) == ["threat"]


def test_the_ai_is_asked_for_words_not_numbers(two):
    w, c, r, *_ = two
    assert "never numbers" in LI.prompt(IM.question(c, r, w, {"how": "conversation", "what": "Robert: Hi", "of": "talk"}))


def test_their_own_answer_is_read_without_its_label(two, monkeypatch):
    from systems import conversation_interest as CI
    w, c, *_ = two
    said = 'I choose: engage_fully\n\n"I would love to go for a walk."'
    monkeypatch.setattr("llm.llm_gate.run_llm_call", lambda coro, **k: (coro.close(), said)[1])
    monkeypatch.setattr("llm.llm_gate.gate_failed", lambda raw: False)
    assert CI._ask(c, w, "x") == ("engage_fully", "I would love to go for a walk.")
