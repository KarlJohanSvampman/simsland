"""How firmly they believe (systems/conviction.py). Run: python -m pytest -q tests/test_conviction.py"""
import os
import sys

os.environ["COGNITION_MODE"] = "local"
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import pytest                                                  # noqa: E402

from test_self_pity import DEFS, wc                            # noqa: E402,F401
from systems import belief_bias as BB, conviction as CV        # noqa: E402

T = DEFS["belief_templates"]
FREE = [b for b, t in T.items() if t.get("category") not in ("religion", "ideology")]
FAITHS = [b for b, t in T.items() if t.get("category") == "religion"]


class Dice:
    def __init__(self, v): self.v = v
    def random(self): return self.v


@pytest.fixture
def one(wc):
    w, c, r = wc
    w["definitions"].update(belief_templates=T, belief_rules=DEFS["belief_rules"])
    c.update(held_beliefs=[FREE[0]], conviction={}, belief_candidates={}, conviction_log=[])
    return w, c, r


def test_starts_at_nothing_and_a_new_one_is_a_candidate(one):
    w, c, _ = one
    assert CV.of(c, FREE[0], w) == 0 and CV.of(c, FREE[1], w) is None
    CV.move(c, w, FREE[1], 5, "heard about it")
    assert c["belief_candidates"][FREE[1]]["conviction"] == -20 and c["held_beliefs"] == [FREE[0]]
    CV.move(c, w, FREE[0], 500, "x")
    assert CV.of(c, FREE[0], w) == 100 and CV.fundamentalist(c, FREE[0], w)
    CV.move(c, w, FREE[2], -5, "never heard of it, and against it")
    assert FREE[2] not in c["belief_candidates"]


def test_worn_thin_goes_and_the_surest_candidate_takes_its_place(one):
    w, c, _ = one
    c["conviction"] = {FREE[0]: -50}
    c["belief_candidates"] = {FREE[1]: {"conviction": -20.0}, FREE[2]: {"conviction": -10.0}}
    CV.day(c, w, Dice(0))
    assert c["held_beliefs"] == [FREE[0]]                        # at -50: not yet
    c["conviction"][FREE[0]] = -60
    CV.day(c, w, Dice(.99))
    assert c["held_beliefs"] == [FREE[0]]                        # a chance, not a rule
    CV.day(c, w, Dice(0))
    assert c["held_beliefs"] == [FREE[2]] and CV.of(c, FREE[2], w) == 0 and FREE[1] in c["belief_candidates"]
    assert FREE[0] not in c["conviction"] and c["_mentality_pending"]


def test_a_candidate_is_adopted_above_minus_one(one):
    w, c, _ = one
    c["belief_candidates"] = {FREE[1]: {"conviction": -1.0}}
    CV.day(c, w, Dice(0))
    assert FREE[1] not in c["held_beliefs"]
    CV.move(c, w, FREE[1], 13, "x")
    CV.day(c, w, Dice(0))
    assert c["held_beliefs"] == [FREE[0], FREE[1]] and CV.of(c, FREE[1], w) == 12 and not c["belief_candidates"]


@pytest.mark.skipif(len(FAITHS) < 2, reason="one religion")
def test_a_firm_faith_isnt_pushed_out_by_a_weaker_one(one):
    w, c, _ = one
    c.update(held_beliefs=[FAITHS[0]], conviction={FAITHS[0]: 40}, belief_candidates={FAITHS[1]: {"conviction": 10.0}})
    CV.day(c, w, Dice(0))
    assert c["held_beliefs"] == [FAITHS[0]]
    c["conviction"][FAITHS[0]] = 0
    CV.day(c, w, Dice(0))
    assert c["held_beliefs"] == [FAITHS[1]]


def test_what_they_see_bears_it_out_or_doesnt_and_firmness_counts(one):
    w, c, r = one
    found = [{"belief": FREE[0], "name": "x", "impressions": {"kindness": 40, "mean": -30}}]
    CV.impressed(c, w, found, ["kindness"], "Robert")
    assert CV.of(c, FREE[0], w) == 3
    CV.impressed(c, w, found, ["mean"], "Robert")
    CV.impressed(c, w, found, ["boring"], "Robert")
    assert CV.of(c, FREE[0], w) == 3 - 4 - .5 and len(c["conviction_log"]) == 3
    c["conviction"][FREE[0]] = 100
    assert CV.weight(c, FREE[0], w) == 2
    c["conviction"][FREE[0]] = -100
    assert CV.weight(c, FREE[0], w) == 0
