"""Voting by inclination (systems/politics.py). Run: python -m pytest -q tests/test_elections.py"""
import os
import sys

os.environ["COGNITION_MODE"] = "local"
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import pytest                                                  # noqa: E402

import sim_loop                                                # noqa: E402,F401
from test_self_pity import DEFS, wc                            # noqa: E402,F401
from systems import personal_items, politics as P              # noqa: E402

DAY = 86400


@pytest.fixture
def w(wc, monkeypatch):
    w, *_ = wc
    w["definitions"].update({k: DEFS[k] for k in ("political_party_templates", "political_inclinations", "political_areas", "politics_rules", "policy_templates", "policy_rules", "tax_rules")})
    monkeypatch.setattr(personal_items, "has_valid_id", lambda c: not c.get("no_id"))
    w.update(election={"next_tick": 500, "campaign_start_tick": 420, "campaign_active": False, "result": "republican"}, news=[], factions={"gang": {"id": "gang", "founded_tick": 1, "members": []}},
             environment={"tax_rate": 0, "health_quality": 0, "crime_solve_rate": 2, "cost_of_living_index": 1.1, "income_tax_rate": 8.0}, pending_effects=[], characters={})
    for i, inc in enumerate(["socialist"] * 4 + ["conservative"] * 3 + ["moderate", "progressive", "authoritarian"]):
        w["characters"][f"c{i}"] = {"id": f"c{i}", "age": 40, "politics": {"conviction": {k: 30 if k == inc else 0 for k in DEFS["political_inclinations"]}, "areas": [], "log": []}}
    return w


def test_a_party_for_each_inclination():
    got = [p["inclination"] for p in DEFS["political_party_templates"].values()]
    assert sorted(got) == sorted(DEFS["political_inclinations"]) and all(a in DEFS["policy_templates"] for p in DEFS["political_party_templates"].values() for a in p["agenda"])


def test_they_vote_for_the_party_of_their_inclination(w):
    P.check_election(w)
    e = w["election"]
    assert e["next_tick"] == w["tick"] + 7 * DAY and e["campaign_active"] and len(e["candidates"]) == 5 and e["days_until_election"] == 7
    assert "gang" in w["factions"] and w["characters"]["c0"]["faction_id"] == "socialist"
    assert w["environment"]["health_quality"] == .7 and w["environment"]["tax_rate"] == .08 and w["environment"]["cost_of_living_index"] == 1.1
    w["tick"] += 6 * DAY
    P.check_election(w)
    assert e["result"] == "republican"                           # not yet
    w["characters"]["c0"]["no_id"] = True
    w["characters"]["c1"]["age"] = 17
    w["characters"]["c9"]["politics"]["conviction"].update(conservative=50)         # changed their mind in the last week
    w["tick"] += DAY
    P.check_election(w)
    assert e["votes"] == {"republican": 4, "democrat": 1, "independent": 1, "socialist": 2, "authoritarian": 0} and e["result"] == "republican"
    assert w["news"][0]["headline"] == "Republican Party wins the election" and any(n["headline"] == "Decided: Lower income tax" for n in w["news"]) and e["next_tick"] == w["tick"] + 182 * DAY
    n = len(w["news"])
    w["tick"] += 600
    P.check_election(w)
    assert len(w["news"]) == n and not e["campaign_active"]      # once, not every eight minutes


def test_the_campaign_talks_to_its_own_once_a_day(w, monkeypatch):
    n = []
    monkeypatch.setattr(P, "nudge_opinion", lambda *a, **k: n.append(1))
    P.check_election(w)
    first = len(n)
    w["tick"] += 300
    P.check_election(w)
    assert first and len(n) == first
    w["tick"] += DAY
    P.check_election(w)
    assert len(n) == 2 * first


def test_bills_go_by_party_too(w):
    w["legislation"] = [{"id": "b", "policy_id": "support_welfare", "status": "pending", "vote_tick": 0}]
    P.resolve_legislation_votes(w)
    b = w["legislation"][0]
    assert b["votes_for"] + b["votes_against"] == 10 and b["votes_for"] >= 5
