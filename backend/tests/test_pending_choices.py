"""The larger decisions they're weighing up (systems/pending_choices.py). Run: python -m pytest -q tests/test_pending_choices.py"""
import os
import sys

os.environ["COGNITION_MODE"] = "local"
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import pytest                                                  # noqa: E402

import sim_loop                                                # noqa: E402,F401
from test_self_pity import wc                                  # noqa: E402,F401
from llm import choices as AI, conversation_tags as CT         # noqa: E402
from systems import pending_choices as PC                      # noqa: E402


class Dice:
    def __init__(self, v): self.v = v
    def random(self): return self.v
    def choice(self, L): return L[-1]
    def randint(self, a, b): return a


@pytest.fixture
def p(wc, monkeypatch):
    w, c, r = wc
    asked = []
    monkeypatch.setattr(PC, "_ask", lambda w_, c_, key, d: asked.append(key))
    for x in (c, r):
        x.update(pending_choices=[], choices_made=[])
    return w, c, r, asked


def test_three_at_most_and_the_bottom_one_makes_way(p):
    w, c, *_ = p
    a, b, d = (PC.add(c, w, t) for t in ("move to the coast", "look for another job", "adopt a dog"))
    assert [x["score"] for x in PC.of(c)] == [0, 0, 0]
    PC.move(c, w, a, 20, "x"); PC.move(c, w, d, 10, "x")
    PC.add(c, w, "study medicine")
    assert [x["what"] for x in PC.of(c)] == ["move to the coast", "adopt a dog", "study medicine"]
    assert PC.add(c, w, "adopting a big dog") is d


def test_the_scores_share_a_hundred(p):
    w, c, *_ = p
    a, b, d = (PC.add(c, w, t) for t in ("move to the coast", "look for another job", "adopt a dog"))
    PC.move(c, w, a, 60, "x"); PC.move(c, w, b, 30, "x"); PC.move(c, w, d, 40, "x")
    assert (a["score"], b["score"], d["score"]) == (40, 20, 40) or sum(x["score"] for x in PC.of(c)) == pytest.approx(100, abs=.3)
    PC.move(c, w, b, -500, "x")
    assert b["score"] == 0 and PC.of(c)[-1] is b


def test_the_weekly_throw(p):
    w, c, _, asked = p
    a, b = PC.add(c, w, "move to the coast"), PC.add(c, w, "walk every day")
    PC.move(c, w, a, 30, "x"); PC.move(c, w, b, 20, "x")
    PC.day(c, w, Dice(0))
    assert len(PC.of(c)) == 2                                     # the first look only sets the day
    w["tick"] += 6 * 86400
    PC.day(c, w, Dice(.4))
    assert len(PC.of(c)) == 2                                     # not a week yet
    w["tick"] += 86400
    PC.day(c, w, Dice(.51))
    assert len(PC.of(c)) == 2 and asked                           # neither; and room for a new idea
    w["tick"] += 7 * 86400
    PC.day(c, w, Dice(.4))
    assert [x["what"] for x in PC.of(c)] == ["move to the coast"] and c["choices_made"][0]["what"] == "walk every day"
    assert "You have decided: walk every day" in PC.prompt_line(c, w)
    assert PC.add(c, w, "walk every day") is None


def test_what_others_think(p):
    w, c, r, _ = p
    n = lambda x: x["name"]
    tag = lambda **k: {"choices": [dict({"same_as": None, "whose": n(c), "what": "look for a new job", "kind": "job", "by": n(r), "opinion": "for"}, **k)]}
    entry = {"participants": [c["id"], r["id"]]}
    PC.after_reading(w, entry, tag())
    x = PC.of(c)[0]
    assert x["score"] == 0 and x["kind"] == "job"                 # suggested: on the list, at 0
    PC.after_reading(w, entry, tag(same_as=x["id"]))
    up = x["score"]
    assert 5 <= up <= 15
    PC.after_reading(w, entry, tag(by=n(c)))
    assert x["score"] == up                                       # their own opinion isn't somebody else's
    PC.after_reading(w, entry, tag(opinion="against"))
    assert x["score"] < up
    PC.after_reading(w, entry, tag(what="sell the house", opinion="against"))
    assert len(PC.of(c)) == 1


def test_looking_into_it(p):
    w, c, _, asked = p
    x = PC.add(c, w, "move to the coast")
    assert PC.pick_for_research(c, w, None, Dice(.99)) is x and PC.pick_for_research(c, w, "whales", Dice(.99)) is None
    done = {"character_id": c["id"], "activity_type": "computer_wiki_research"}
    c["_weighing"] = x["id"]
    PC.researched(done, w, Dice(.9))
    assert x["score"] == 0 and x["lists"][0]["lifted"] is False and asked == ["proscons"]
    PC.researched(done, w, Dice(0))
    assert x["score"] == 0                                        # that was looking up something else
    c["_weighing"] = x["id"]
    PC.researched(done, w, Dice(0))
    assert x["score"] == 10


def test_the_answers_come_back(wc, monkeypatch):
    from systems import bg_llm
    w, c, _ = wc
    c["pending_choices"] = []
    monkeypatch.setattr(AI, "_ask", lambda *a, **k: "WHAT: Look for a new job.\nKIND: job\nWHY: bored at work")
    got = AI.idea({"about": "x", "not": []})
    assert got == {"what": "look for a new job", "kind": "job", "why": "bored at work"}
    monkeypatch.setattr(bg_llm, "take", lambda k: (True, got))
    PC._answer(w, {"owner": f"{PC.OWNER}:{c['id']}", "key": "idea", "payload": {"tick": 1, "tries": 1}})
    x = c["pending_choices"][0]
    assert x["what"] == "look for a new job"
    monkeypatch.setattr(AI, "_ask", lambda *a, **k: "PROS: more money; nicer people\nCONS: less time")
    lists = AI.pros_and_cons({"about": "x", "name": "A", "what": "y"})
    x["lists"] = [{"tick": 1, "pros": [], "cons": [], "lifted": True}]
    monkeypatch.setattr(bg_llm, "take", lambda k: (True, lists))
    PC._answer(w, {"owner": f"{PC.OWNER}:{c['id']}", "key": "proscons", "payload": {"tick": 1, "tries": 1, "choice": x["id"]}})
    assert x["lists"][0]["pros"] == ["more money", "nicer people"]
    from systems.topic_facts import facts
    assert facts(["my_choices"], c, {"id": "z"}, w) == ["whether to look for a new job (for: more money; against: less time)"]


def test_the_reader_keeps_what_is_usable():
    got = CT._clean({"subject": "Work", "choices": [{"same_as": "ch_1", "opinion": "FOR"}, {"what": None}, {"same_as": "zz", "what": "move", "by": "Bo"}]}, set(),
                    {"choices": [{"id": "ch_1", "whose": "Ann", "what": "x"}]})["choices"]
    assert [g["same_as"] for g in got] == ["ch_1", None] and got[0]["opinion"] == "for"


def test_going_ahead(p, monkeypatch):
    w, c, *_ = p
    from systems import life_plans
    raised = []
    monkeypatch.setattr(life_plans, "raise_plan", lambda c_, w_, t, **k: raised.append(t))
    c["household_id"] = c.get("household_id") or "h"
    PC.decide(c, w, PC.add(c, w, "look for a new job", "job"))
    assert c["job_searching"]
    PC.decide(c, w, PC.add(c, w, "buy a boat", "purchase"))
    assert raised == ["buy a boat"] and not PC.of(c)
