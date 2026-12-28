"""What they like to talk about (systems/topic_lists.py). Run: python -m pytest -q tests/test_topic_lists.py"""
import os
import random
import sys

os.environ["COGNITION_MODE"] = "local"
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import pytest                                                  # noqa: E402

import sim_loop                                                # noqa: E402,F401
from test_self_pity import DEFS, wc                            # noqa: E402,F401
from llm import topic_reader as TR, talk_script as TS          # noqa: E402
from systems import conviction as CV, topic_facts as TF, topic_lists as TL  # noqa: E402

CATS = DEFS["conversation_categories"]


@pytest.fixture
def two(wc):
    w, c, r = wc
    w["definitions"].update({k: DEFS[k] for k in ("conversation_categories", "conversation_rules", "belief_templates", "belief_rules")})
    for x in (c, r):
        x.update(topic_lists={}, excluded_topics={}, held_beliefs=[], conviction={}, belief_candidates={}, hobbies=["chess"])
        x.pop("_topic_traits", None)
    return w, c, r


def _set(c, o, w, ids):
    TL.of(c, o, w)
    c["topic_lists"][o["id"]]["topics"] = [TL._new(i, 0) for i in ids]


def ids(c, o):
    return [x["id"] for x in c["topic_lists"][o["id"]]["topics"]]


def test_definitions_name_facts_and_acts_that_exist():
    from systems.conversation_acts import ACTS
    for k, t in CATS.items():
        for s, x in t["topics"].items():
            assert set(x.get("facts") or []) <= set(TF.FACTS) and x.get("act", "share") in ACTS, (k, s)
    for t in DEFS["trait_templates"].values():
        assert all(TL.known({"definitions": DEFS}, i) for i in (t.get("liked_topics") or []) + (t.get("excluded_topics") or []))


def test_ten_of_them_without_the_excluded_and_traits_add_to_both(two):
    w, c, r = two
    c["traits"] = ["sexually_shy", "romantic"]
    c["excluded_topics"] = {"beliefs": "taboo"}
    for _ in range(20):
        c["topic_lists"] = {}
        got = [x["id"] for x in TL.of(c, r, w)]
        assert len(got) == len(set(got)) == 10 and "beliefs" not in got
    assert "sex" not in TL.topics_for(c, r, w, "romance") and "romance/sex" in TL.excluded(c, w)
    first = 0
    for _ in range(200):
        c["topic_lists"] = {}
        first += "romance" in [x["id"] for x in TL.of(c, r, w)][:5]
    assert first > 100


def test_no_love_life_between_a_grown_up_and_a_child(two):
    w, c, r = two
    r["age"] = 16
    assert not TL.topics_for(c, r, w, "romance") and "romance" not in TL._possible(r, c, w)
    c["age"] = 16
    assert "sex" not in TL.topics_for(c, r, w, "romance") and "emotions" in TL.topics_for(c, r, w, "romance")


def test_talked_overheard_turned_down(two):
    w, c, r = two
    k = next(x for x in w["characters"].values() if x not in (c, r))
    for a in (c, r):
        for b in (c, r, k):
            if a is not b:
                _set(a, b, w, ["art", "media", "gossip"])
    conv = {"id": "x", "participants": [c["id"], r["id"]], "talk": {"category": "media", "topic": None}}
    TL.finished(w, conv, conv["participants"], [{"speaker": c["id"]}, {"speaker": r["id"]}])
    assert ids(c, r) == ids(r, c) == ["art", "gossip", "media"] and ids(r, k) == ["media", "art", "gossip"] and ids(c, k) == ["art", "media", "gossip"]
    x = c["topic_lists"][r["id"]]["topics"][-1]
    assert x["talks"] == 1 and x["last"] == w["tick"]
    TL.finished(w, conv, conv["participants"], [{"speaker": c["id"]}])
    assert x["talks"] == 1                                       # once
    _set(k, c, w, ["art", "media"])
    TL.overheard(k, w, conv)
    assert ids(k, c) == ["media", "art"]
    TL.turned_down(c, r, w, "art")
    assert ids(c, r)[-1] == "art" and c["topic_lists"][r["id"]]["topics"][-1]["rejects"] == 1 and TL.left_alone(c, r["id"], w)


def test_the_hourly_and_the_daily_look(two):
    w, c, r = two
    _set(c, r, w, ["art", "media", "gossip", "plans"])
    L = c["topic_lists"][r["id"]]["topics"]
    for x, t in zip(L, (90, 80, 10, 50)):
        x["last"] = t
    TL.hour(c, w)
    assert ids(c, r) == ["art", "gossip", "plans", "media"]
    c["topic_lists"] = {}
    TL.of(c, r, w)
    before = ids(c, r)
    TL.day(c, w)
    after = ids(c, r)
    assert after[:9] == before[:9] and after[9] not in before
    c["excluded_topics"]["art"] = "taboo"
    TL.day(c, w)
    assert "art" not in ids(c, r) and len(ids(c, r)) == 10


def test_how_far_down_decides(two):
    w, c, r = two
    _set(r, c, w, ["art", "inquiry", "gossip", "plans", "media"])
    t = lambda k: {"category": k, "topic": None}
    assert TL.stance(r, c, w, t("art"))["engagement"] == "engage_fully" and TL.stance(r, c, w, t("media"))["engagement"] == "engage_briefly"
    no = TL.stance(r, c, w, t("projects"), rng=type("R", (), {"random": lambda s: 0})())
    assert no["position"] is None and no["instead"] == "art"
    assert TL.stance(r, c, w, t("projects"), rng=type("R", (), {"random": lambda s: .99})())["instead"] is None
    assert "Politely" in TL.said_to_listener(w, t("projects"), no, "Ann") and "suggest" in TL.said_to_listener(w, t("projects"), no, "Ann")


def test_what_the_opener_is_about(two, monkeypatch):
    w, c, r = two
    monkeypatch.setattr(TR, "read", lambda *a, **k: (_ for _ in ()).throw(AssertionError("asked")))
    got = TL.settle(c, r, w, {"topic": "art/music", "subject": "that band"}, "Heard them?")
    assert got == {"category": "art", "topic": "music", "subject": "that band"}
    c["_conv_acts"] = {r["id"]: {"act": "request", "need": True, "intention": "ask_for_help"}}
    assert TL.settle(c, r, w, {"conv_act": "request", "topic": "art"}, "Help me?") is None
    monkeypatch.setattr(TR, "read", lambda *a, **k: (None, None))
    c["_conv_acts"] = {}
    assert TL.settle(c, r, w, {"topic": "dinner"}, "Dinner's ready!") is None


def test_the_reader(monkeypatch):
    cats = {"art": ("Art", ["music"]), "off_grid": ("Trips", ["my_trip"])}
    for said, want in (("art/music", ("art", "music")), ("Category: off_grid", ("off_grid", None)), ("none", (None, None)), ("hello", ("art", None)), (None, (None, None))):
        monkeypatch.setattr(TR, "_ask", lambda *a, _s=said, **k: _s)
        assert TR.read("x", cats, "art") == want
    monkeypatch.setattr(TR, "_ask", lambda *a, **k: "WINNER: Robert\nWHY: He had facts.")
    assert TR.better_arguments({"a": "Joseph X", "b": "Robert Y", "belief": "b", "text": "t"}) == {"winner": "b", "why": "He had facts."}


def test_beliefs_are_shared_or_argued_over(two):
    w, c, r = two
    c.update(held_beliefs=["flat_earth", "democracy"], conviction={"democracy": 30})
    r["held_beliefs"] = ["democracy", "aliens_among_us"]
    talk = TL.settle(c, r, w, {"topic": "beliefs"}, "x")
    assert talk["belief"] == "democracy" and talk["shared"] and talk["topic"] == "share"
    TL._beliefs(w, {"id": "x"}, c, r, [], talk)
    assert CV.of(c, "democracy", w) == 35 and CV.of(r, "democracy", w) == 5
    c["conviction"]["flat_earth"] = 60
    assert TL.settle(c, r, w, {"topic": "beliefs"}, "x")["topic"] == "convince"
    TL.lose(w, c, r, "flat_earth", {"winner": "b"})
    assert CV.of(c, "flat_earth", w) == 52
    TL.lose(w, c, r, "flat_earth", {"winner": "a"})
    assert CV.of(r, "aliens_among_us", w) == -8 and CV.of(r, "flat_earth", w) == -15 and "flat_earth" in r["belief_candidates"]


def test_the_writer_is_told_and_says_what_it_picked(two):
    w, c, r = two
    talk = {"category": "personal_interest", "topic": None, "subject": None}
    req = TS.build_request(w, c, r, "call", talk=talk)
    text = TS._prompt(req)
    assert "TOPIC:" in text and "shared_hobby" in text and "chess" in text
    a, b = req["a_name"], req["b_name"]
    lines = TS.parse(req, f"TOPIC: shared_hobby | the chess club\n{a} [question|follow_up]: Playing tonight?\n{b} [answer|elaborate]: Sure.")
    assert len(lines) == 2 and lines[0]["topic_pick"] == "shared_hobby | the chess club"
    conv = {"talk": talk}
    TL.picked(w, conv, lines[0]["topic_pick"])
    assert talk["topic"] == "shared_hobby" and talk["subject"] == "the chess club"


def test_common_ground_counts_once_a_day(two):
    from social.standing import score
    w, c, r = two
    was = score(c, r["id"])
    TL.common_interest(c, r, w, "art")
    once = score(c, r["id"])
    TL.common_interest(r, c, w, "art")
    assert once > was and score(c, r["id"]) == once


def test_every_fact_can_be_asked_for(two):
    w, c, r = two
    for n in TF.FACTS:
        assert isinstance(TF.FACTS[n](c, r, w), list), n
