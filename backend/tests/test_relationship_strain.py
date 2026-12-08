"""Unmet romance/intimacy -> grievances (avoidance / selfishness), rows that turn into the real issue, affairs."""
import os
import random
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from systems import relationship_strain as RS


def _world():
    m = {"id": "m", "name": "Margaret Moore", "first_name": "Margaret", "age": 28, "household_id": "h", "stress": 84,
         "traits": ["low_self_control"], "lt_needs": {"romance": {"frustration": 0.8}, "intimacy": {"frustration": 0.75}},
         "relationships": {"p": {"labels": ["partner"]}, "j": {"attraction": 40, "labels": ["friend"]}}}
    p = {"id": "p", "name": "Patrick Moore", "first_name": "Patrick", "age": 30, "household_id": "h", "stress": 70,
         "lt_needs": {"romance": {"frustration": 0.1}}, "relationships": {"m": {"labels": ["partner"]}}}
    j = {"id": "j", "name": "James Hill", "first_name": "James", "age": 33, "household_id": "x",
         "relationships": {"m": {"romantic_interest": 10}}}
    return {"tick": 100000, "characters": {"m": m, "p": p, "j": j}, "households": {}, "social_issues": {}}, m, p, j


def _quiet(monkeypatch):
    import systems.grievances as G
    calls = []
    monkeypatch.setattr(G, "add_grievance", lambda c, by, et, w, severity=None, details=None: (
        calls.append((c["id"], by, et)), c.setdefault("grievances", []).append(
            {"caused_by": by, "event_type": et, "weight": severity or 5})))
    import systems.conversation_motivation as CM
    raised = []
    monkeypatch.setattr(CM, "raise_intention", lambda c, w, it, t=None, s=0.5, r="", **k: raised.append((c["id"], it, t)))
    return calls, raised


def test_partner_and_strain():
    w, m, p, j = _world()
    assert RS.partner_of(m, w) is p and RS.strain(m) == 0.8
    assert RS.underlying(m, p, w).startswith("how Patrick keeps avoiding romance and intimacy")
    assert RS.underlying(m, j, w) is None and RS.underlying(p, m, w) is None


def test_press_avoidance_and_selfish(monkeypatch):
    w, m, p, j = _world()
    calls, raised = _quiet(monkeypatch)
    assert RS.press(m, w) is p
    assert ("m", "p", "partner_avoidance") in calls and ("p", "m", "partner_selfish") in calls
    assert ("m", "resolve_tension", "p") in raised
    assert RS.press(m, w) is None                      # once a day


def test_row_turns_into_the_real_thing():
    w, m, p, j = _world()
    conf = {"id": "c1", "parties": ["m", "p"], "topic": "the household budget"}
    assert RS.escalation_bonus(w, conf, "m") > 0.15 and RS.escalation_bonus(w, conf, "p") == 0
    RS.surface(w, conf)
    said = m["cognition"]["staged_knowledge"][-1]
    assert "never really about the household budget" in said and "avoiding" in said
    assert "always about what they want" in p["cognition"]["staged_knowledge"][-1]
    RS.surface(w, conf)
    assert len(m["cognition"]["staged_knowledge"]) == 1


def test_affair_tempt_then_returned(monkeypatch):
    w, m, p, j = _world()
    _quiet(monkeypatch)
    assert RS.tempt(m, w, random.Random(0)) is None     # no resentment yet
    m["grievances"] = [{"caused_by": "p", "weight": 12}]
    o = None
    for i in range(400):
        o = RS.tempt(m, w, random.Random(i))
        if o:
            break
    assert o is j and "forbidden_attraction" in m["relationships"]["j"]["labels"]
    assert RS.progress(m, w) is None                   # not returned yet
    j["relationships"]["m"]["romantic_interest"] = 50
    assert RS.progress(m, w) is j
    assert "affair" in m["relationships"]["j"]["labels"] and "affair" in j["relationships"]["m"]["labels"]


def test_family_and_housemates_never_candidates(monkeypatch):
    w, m, p, j = _world()
    m["relationships"]["j"]["labels"] = ["sibling"]
    assert RS._candidates(m, w, p) == []
    m["relationships"]["j"]["labels"] = []
    j["household_id"] = "h"
    assert RS._candidates(m, w, p) == []
