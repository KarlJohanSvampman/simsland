"""Policies, taxes, diplomacy and promises. Run: python -m pytest -q tests/test_policies.py"""
import os
import random
import sys

os.environ["COGNITION_MODE"] = "local"
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import pytest                                                  # noqa: E402

import sim_loop                                                # noqa: E402,F401
from llm import promise_writer                                 # noqa: E402
from systems import bg_llm, diplomacy as D, government_budget as GB, news_habit as NH, policies as P, politics as Pol, promises as Pr, taxes as T  # noqa: E402
from test_self_pity import DEFS, wc                            # noqa: E402,F401

DAY = 86400
KINDS = {"price", "cost", "income_tax", "company_tax", "sales_tax", "deduction", "payment", "stat", "crime", "industry", "tourism", "threat", "unrest", "tension", "war", "peace", "late_tax"}


@pytest.fixture
def w(wc):
    w, a, b = wc
    w["definitions"].update({k: DEFS[k] for k in ("policy_templates", "policy_rules", "tax_rules", "political_party_templates", "political_inclinations", "political_areas",
                                                  "politics_rules", "community_stats_config", "prop_templates", "job_templates", "event_templates", "impression_templates", "meter_templates")})
    w["calendar"].update(year=2027, month=3, day=1)
    w.update(news=[], policies=[], election={"result": "republican", "next_tick": w["tick"] + 90 * DAY, "campaign_start_tick": w["tick"] + 60 * DAY, "v": 2}, legislation=[])
    for c in w["characters"].values():
        c.update(politics={"conviction": {k: 0 for k in DEFS["political_inclinations"]}, "areas": [], "log": []}, military_ties=[])
    a.update(employed=True, job={"average_salary": 60000})
    lean(a, "conservative")
    lean(b, "socialist")
    return w


def lean(c, k):
    c["politics"]["conviction"].update({k: 50})


def two(w):
    return w["characters"]["joseph"], w["characters"]["robert"]


def on(w, *ids):
    for i in ids:
        P.enact(w, i, country="veldania")["effect_at"] = w["tick"]


def test_every_template_is_whole():
    t = DEFS["policy_templates"]
    assert {x["type"] for x in t.values()} == {"subsidy", "deduction", "tariff", "crackdown", "tax", "diplomacy"}
    for k, x in t.items():
        assert set(x["approval"]) == set(DEFS["political_inclinations"]) and all(-100 <= v <= 100 for v in x["approval"].values()), k
        assert x["area"] in DEFS["political_areas"] and {e["kind"] for e in x["effects"]} <= KINDS and x["effects"], k


def test_what_they_think_of_it(w):
    a, b = two(w)
    assert P.view(a, w, "increase_policing") == 75 and P.view(b, w, "increase_policing") == -35
    assert P.view(a, w, "lower_taxes") == 100 and "pay less" in P.stake(a, w, "lower_taxes")[1]       # what's in it for them on top
    lean(b, "progressive")
    assert P.view(b, w, "increase_policing") == -32.5                                 # both, as sure as they are of each
    on(w, "increase_policing")
    assert "strongly for \"Crackdown on crime\"" in P.prompt_line(a, w)


def test_passed_begins_and_ends(w):
    p = P.enact(w, "import_tariffs")
    assert w["news"][-1]["headline"] == "Decided: Tariffs on imported goods" and not P.working(w) and P.enact(w, "import_tariffs") is None
    w["tick"] = p["effect_at"]
    P.day(w)
    assert P.working(w) == [p] and w["news"][-1]["headline"].startswith("From today")
    P.enact(w, "free_trade")
    assert [x["id"] for x in P.in_office(w)] == ["free_trade"]                       # they don't go together


def test_prices_bills_and_crime(w):
    lamp, bread = {"category": "electronics"}, {"category": "food"}
    base = P.price_factor(w, lamp)
    assert base == pytest.approx(1.06) and P.price_factor(w, bread) == 1
    on(w, "import_tariffs", "food_subsidy", "drug_crackdown", "energy_subsidy")
    assert P.price_factor(w, lamp) == pytest.approx(1.06 * 1.18) and P.price_factor(w, {**lamp, "imported": False}) == pytest.approx(base)
    assert P.price_factor(w, bread) == pytest.approx(.88) and P.cost_factor(w, "illegal_drugs") == 1.7 and P.cost_factor(w, "electricity") == .75
    assert P.crime_factor(w, "drugs") == .6 and P.crime_factor(w, "desperate") == 1.6 and P.crime_factor(w, "any") == 1
    from systems.housing import weekly_home_expenses
    assert weekly_home_expenses({"rent": 100, "electricity": 20}, w, {}) == 115


def test_income_tax_by_income_and_the_return(w):
    a, _ = two(w)
    y = T.on_income(w, 60000)
    assert y == pytest.approx(33000 * .10 + 15000 * .16) and T.on_income(w, 200000) / 200000 > y / 60000
    w["calendar"].update(year=2026, month=12)
    for _ in range(6):
        T.monthly(a, w)
    w["calendar"].update(year=2027, month=1)
    assert T.monthly(a, w) == round(y / 12, 2) and a["tax_year"]["year"] == 2026 and a["tax_year"]["income"] == 35000    # taken on the first, for December
    w["calendar"].update(month=4, day=10)
    on(w, "veteran_deduction")
    a["military"], a["expectations"] = {"status": "veteran"}, {}
    h, rich = w["households"][a["household_id"]], 0
    rich = h.get("wealth") or 0
    got = T.declare(a, w)
    assert got["back"] == pytest.approx(800) and h["wealth"] == pytest.approx(rich + 800) and got["off"][0][1] == 8000
    assert T.declare(a, w) is None and T.late(a, w) == 0                              # once
    a["tax_year"].pop("declared")
    on(w, "tax_fraud_crackdown")
    assert T.late(a, w) >= 100 and a["government_debt"] >= 100                       # twice the usual


def test_the_towns_numbers_go_there_slowly_and_back(w):
    env = w["environment"]
    env["crime_solve_rate"] = .5
    on(w, "anti_corruption_reform")
    P.day(w)
    assert .5 < env["crime_solve_rate"] < .502
    for _ in range(80):
        P.day(w)
    assert env["crime_solve_rate"] == pytest.approx(.55, abs=1e-3)
    P.end(w, "anti_corruption_reform")
    for _ in range(80):
        P.day(w)
    assert env["crime_solve_rate"] == pytest.approx(.5, abs=1e-3)
    assert GB.strength(w) == 100
    on(w, "lower_taxes")
    assert GB.strength(w) == 92


def test_bills(w):
    rng = random.Random(3)
    b = Pol.schedule_upcoming_legislation(w, rng)
    assert b and b["status"] == "pending" and Pol.schedule_upcoming_legislation(w, rng) is None and 14 * DAY <= b["vote_tick"] - w["tick"] <= 28 * DAY
    b.update(policy_id="increase_policing", what="enact")
    for c in w["characters"].values():
        c["politics"]["conviction"] = {**dict.fromkeys(DEFS["political_inclinations"], 0), "conservative": 40}
    w["tick"] = b["vote_tick"]
    Pol.resolve_legislation_votes(w)
    assert b["status"] == "passed" and b["votes_against"] == 0 and [p["id"] for p in P.in_office(w)] == ["increase_policing"]
    seen = {Pol._bill(w, "socialist", random.Random(i))[0:2] for i in range(60)}
    assert ("repeal", "increase_policing") in seen and not any(pid == "war" for _, pid in seen)      # no quarrel, no war


def test_war(w, monkeypatch):
    a, b = two(w)
    D.state(w)["tension"]["veldania"] = 90
    assert Pol._possible(w, "war", DEFS["policy_templates"]["war"]) == "veldania"
    a["military"] = {"status": "veteran"}
    b["military_ties"] = [{"name": "Rosa", "relation": "sister", "close": True, "status": "serving"}]
    monkeypatch.setattr(random, "uniform", lambda x, y: x)
    p = P.enact(w, "war", country="veldania")
    w["tick"] = p["effect_at"]
    P.day(w)
    assert D.at_war(w) is p and b["military_ties"][0]["status"] == "deployed" and any("Rosa" in x["subject"]["label"] for x in __import__("systems.worry_cases", fromlist=["x"])._cases(b).values())
    assert P.industry_percent(w, "engineering") == 22 and P.industry_percent(w, "food_and_drink") < 0 and D.threat(w) > 30
    D._war_day(w, random.Random(1))
    item = w["news"][-1]
    assert item["about"] == "war" and "Veldania" in D.prompt_line(b, w)
    item["sentiment"] = "negative"
    for c in (a, b):
        NH.saw(c, w, item)
    assert any("my own time as a soldier" in m["text"] for m in a["memories"]) and any("Rosa" in m["text"] for m in b["memories"][-3:])
    D.killed(b, w, b["military_ties"][0], "Veldania")
    assert "killed as a soldier" in D.prompt_line(b, w)
    P.enact(w, "peace_treaty", country="veldania")
    assert D.at_war(w) is None and any("is over" in n["headline"] for n in w["news"])


def test_a_threat_closes_the_centre_and_a_protest_is_in_the_way(w):
    a, _ = two(w)
    D._alert(w, random.Random(1))
    assert D.closed(w, "cafe") and D.closed(w, "leisure:band") and not D.closed(w, "shopping") and not D.closed(w, "work")
    from systems.offgrid import send_offgrid
    assert not send_offgrid(a, w, "gym", 40)
    on(w, "increase_policing")
    got = D.protest(w, P.in_office(w)[0], random.Random(1))
    assert got["until"] - got["start"] == 3 * 3600 and D.delay_minutes(w, "work") == 0
    w["tick"] = got["start"] + 60
    assert D.delay_minutes(w, "work") == 30
    w["tick"] += 5 * DAY
    D.day(w, random.Random(5))
    assert not D.closed(w, "cafe") and not D.delay_minutes(w, "work")


def test_promises(w, monkeypatch):
    assert [Pr.how_many(s) for s in (30, 50, 59.9, 60, 74, 100)] == [1, 1, 1, 2, 3, 6]
    assert sum(Pr.seats({"a": 5, "b": 3, "c": 0}).values()) == Pr.SEATS
    monkeypatch.setattr(bg_llm, "submit", lambda *a, **k: True)
    o = Pr.take_office(w, "republican", {"republican": 7, "democrat": 3}, random.Random(2))
    assert len(o["promises"]) == 3 and all(p["title"] and p["progress"] == 0 for p in o["promises"])
    monkeypatch.setattr(bg_llm, "take", lambda k: (True, {o["promises"][0]["area"]: {"title": "Double the patrols", "hope": "Nobody is afraid at night."}}))
    Pr._words(w, {"payload": {}})
    assert o["promises"][0]["title"] == "Double the patrols" and "Double the patrols" in w["news"][-1]["headline"]
    before, w["tick"] = w["tick"], w["tick"] + 30 * DAY
    Pr.day(w, random.Random(1))
    total = sum(p["progress"] for p in o["promises"])
    assert 4.7 <= total <= 45.3 and o["checked"] == before + 30 * DAY
    Pr.day(w, random.Random(1))
    assert sum(p["progress"] for p in o["promises"]) == total                         # once a month
    o["promises"][0]["progress"] = 99
    Pr.month(w, random.Random(1))
    assert o["promises"][0]["progress"] == 100 and any(n["headline"] == "Promise kept: Double the patrols" for n in w["news"])
    w["election"].update(campaign_active=True, candidates=["republican", "democrat"])
    a, _ = two(w)
    for i in range(12):
        n = Pr._campaign(w, random.Random(i))
        NH.saw(a, w, n)
    ways = {n["campaign"]["way"] for n in w["news"] if n.get("campaign")}
    assert min(ways) < 0 < max(ways) and any("campaign" in x["why"] for x in a["politics"]["log"])
    done = Pr.leave_office(w)
    assert [p["kept"] for p in done["promises"]] == [True, False, False] and w["past_offices"] == [done] and Pr.office(w) is None
    got = promise_writer.parse("**Crime** | Safer streets for all | Fewer break-ins.\nnonsense\neducation | Smaller classes | x", {"crime": "", "education": ""})
    assert got["crime"]["title"] == "Safer streets for all" and set(got) == {"crime", "education"}


def test_the_window_shows_it(w):
    import json
    from systems.policy_view import overview
    on(w, "drug_crackdown", "sanctions")
    D.day(w, random.Random(9))
    Pr.take_office(w, "democrat", {"democrat": 6, "republican": 4}, random.Random(1))
    got = overview(w)
    json.dumps(got)
    assert [x["title"] for x in got["policies"]] == ["Crackdown on drugs", "Sanctions against Veldania"] and got["office"]["name"] == "Democratic Party" and got["abroad"]["countries"]
