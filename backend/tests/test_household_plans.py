"""Household budget, formal suggestions (votes) and long-term plans: provisional budget from real income and bills,
the monthly savings transfer into buckets, spending counted against the tier; a suggestion scheduled in every voter's
calendar, voted on and applied; plans raised, researched to an estimate, voted on, funded and carried out."""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest

DEFS = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
                    "simulations", "default", "definitions.json")


@pytest.fixture(scope="module")
def defs():
    with open(DEFS) as f:
        return json.load(f)


def _person(world, cid, name, age, salary, balance):
    from systems.personal_items import make_wallet, make_bank_card, make_item
    from systems.banking import open_account
    acct = open_account(world, "bank_jpmc", cid, balance)
    wallet = make_wallet(50, owner_id=cid, contents=[make_bank_card("JPMC", acct, owner_id=cid)])
    c = {"id": cid, "name": name, "age": age, "household_id": "h1", "job": {"average_salary": salary},
         "inventory": [wallet, {"id": f"phone_{cid}", "object_type": "phone", "name": "phone", "owner_id": cid}], "traits": [], "memories": [],
         "schedule": {"week": {}}, "dated_plans": [], "relationships": {}, "x": 5, "y": 5, "building_id": "house_1"}
    world["characters"][cid] = c
    return c


@pytest.fixture
def world(defs, monkeypatch):
    import brain.cognition_scheduler as CS
    monkeypatch.setattr(CS, "wake_character", lambda *a, **k: None)
    import llm.llm_gate as G
    monkeypatch.setattr(G, "run_llm_call", lambda coro, **k: (coro.close(), None)[1])
    w = {"tick": 1000, "definitions": defs, "characters": {}, "banks": {}, "props": [], "buildings": [],
         "calendar": {"year": 2026, "month": 12, "day": 5, "hour": 10, "minute": 0, "weekday": "Saturday"},
         "households": {"h1": {"id": "h1", "members": ["a", "b", "k"], "home_id": "house_1",
                               "building_ids": ["house_1"], "family_name": "Carter", "loans": {}}}}
    _person(w, "a", "Ann Carter", 40, 60000, 5000)
    _person(w, "b", "Bob Carter", 42, 36000, 3000)
    _person(w, "k", "Kim Carter", 16, 0, 0)
    return w


def test_provisional_budget_and_monthly_transfer(world):
    from systems import household_budget as HB
    h = world["households"]["h1"]
    b = HB.budget(world, h)
    assert not b["agreed"] and b["income_monthly"] == 8000 and b["savings"]["monthly"] == 400
    assert b["fixed_monthly"]["food"] > 0
    HB.monthly_transfer(world, h)
    assert HB.savings_balance(world, h) == 400
    from systems.banking import get_balance
    assert get_balance(world, *HB.bank_account(world["characters"]["a"])) == 4750      # 250 of 400 (by income)
    assert HB.buckets(world, h)[HB.EMERGENCY] == 400
    HB.note_spend(world["characters"]["a"], world, 1_000_000)
    assert b["actuals"]["over_by"] > 0 and "over this month" in world["characters"]["a"]["cognition"]["staged_knowledge"][-1]


def test_budget_vote(world, monkeypatch):
    from systems import formal_suggestions as FS, household_budget as HB
    a, b = world["characters"]["a"], world["characters"]["b"]
    s = FS.raise_suggestion(a, world, "we need to save more money")
    assert s["subject"] == {"kind": "budget"} and s["voters"] == ["a", "b"] and s["advisory"] == ["k"]
    assert {p["activity"] for p in a["dated_plans"]} == {"household_meeting"}
    assert any(p["activity"] == "household_meeting" for p in b["dated_plans"])
    tight = next(x for x in s["alternatives"] if (x["effects"] or {}).get("tier") == "tight")
    FS.cast(world, s, a, tight["id"], "we have to")
    FS.cast(world, s, b, tight["id"])
    FS.decide(world, s)
    budget = HB.budget(world, world["households"]["h1"])
    assert budget["spending_tier"] == "tight" and budget["agreed"] and budget["savings"]["monthly"] == tight["effects"]["savings_monthly"]
    assert "outvoted" not in a["cognition"]["staged_knowledge"][-1]


def test_tie_goes_cautious(world):
    from systems import formal_suggestions as FS
    a, b = world["characters"]["a"], world["characters"]["b"]
    s = FS.raise_suggestion(a, world, "get a dog", statement="Get a dog?", alternatives=[
        {"id": "a", "label": "Get a dog", "effects": {}}, {"id": "none", "label": "Not now", "effects": {}}])
    FS.cast(world, s, a, "a")
    FS.cast(world, s, b, "Not now")
    assert FS.decide(world, s) == "none"
    assert world["households"]["h1"]["decisions"][-1]["decided"] == "Not now"


def test_meeting_vote_through_sweep(world, monkeypatch):
    from systems import formal_suggestions as FS, bg_llm
    a = world["characters"]["a"]
    s = FS.raise_suggestion(a, world, "budget")
    monkeypatch.setattr(bg_llm, "submit", lambda key, fn, req: True)
    monkeypatch.setattr(bg_llm, "take", lambda key: (True, {"choice": "keep", "why": "fine as it is"}))
    h, m = s["meeting"]["start"].split(":")
    world["calendar"].update(day=int(s["meeting"]["date"][-2:]), hour=int(h), minute=int(m) + FS.VOTE_AFTER_MIN)
    FS.sweep(world)
    assert s["status"] == "decided" and s["result"] == "keep" and len(s["votes"]) == 2


def test_plan_research_vote_fund_and_buy(world, monkeypatch):
    from systems import life_plans as LP, household_budget as HB, formal_suggestions as FS
    import systems.action_router as AR
    monkeypatch.setattr(AR, "_occupy", lambda c, w, act: act)
    a, b = world["characters"]["a"], world["characters"]["b"]
    h = world["households"]["h1"]
    plan = LP.raise_plan(a, world, "we should get an RV for road trips")
    assert plan["kind"] == "vehicle" and plan["details"]["variant"] == "rv" and plan["stage"] == "idea"
    assert any(p["activity"] == "plan_research" for p in a["dated_plans"])
    for _ in range(plan["research"]["needed"]):
        assert LP.start_research(a, world, "the RV")
        LP.research_done(a, world, a["activity"])
    est = plan["estimate"]
    assert plan["stage"] == "estimated" and est["total"] > 20000 and est["confidence"] == 0.9
    assert any(i["type"] == "suggest_plan_vote" for i in a.get("active_intentions") or [])
    s = FS.raise_suggestion(a, world, "how do we pay for the RV")
    assert s["subject"] == {"kind": "life_plan", "id": plan["id"]} and plan["stage"] == "proposed"
    ids = [x["id"] for x in s["alternatives"]]
    assert "none" in ids and any(i.startswith("save_") for i in ids)
    save = next(x for x in s["alternatives"] if x["id"].startswith("save_"))
    FS.cast(world, s, a, save["id"])
    FS.cast(world, s, b, save["id"])
    FS.decide(world, s)
    assert plan["stage"] == "funding" and HB.budget(world, h)["savings"]["buckets"][plan["id"]] > 0
    HB.savings_account(world, h)
    from systems.banking import deposit
    assert HB.deposit_to_bucket(world, h, plan["id"], est["total"])
    LP.check_funding(world, h)
    assert plan["stage"] == "ready" and plan["start_date"]
    import systems.vehicles as VH
    spawned = []
    monkeypatch.setattr(VH, "spawn_vehicle", lambda w, hh, bld, template_id=None, owner_id=None, **k: spawned.append(template_id))
    LP.on_start(a, world, {"plan_id": plan["id"]})
    assert spawned == ["rv_a"] and plan["stage"] == "done" and HB.buckets(world, h).get(plan["id"], 0) == 0


def test_camping_needs_gear(world):
    from systems import life_plans as LP
    from systems.personal_items import make_item
    a = world["characters"]["a"]
    plan = LP.raise_plan(a, world, "a camping trip in the woods")
    assert plan["template"] == "camping"
    assert LP.lines_for(world, plan)[0][0] == "tent and sleeping bags"
    a["inventory"].append(make_item("tent", world=world, owner_id="a"))
    assert LP.lines_for(world, plan)[0][0] == "campsite"


def test_vacation_goes_away_together(world, monkeypatch):
    from systems import life_plans as LP, household_budget as HB
    import systems.offgrid as O
    sent = []
    monkeypatch.setattr(O, "send_offgrid", lambda c, w, reason, minutes: sent.append((c["id"], reason, minutes)) or True)
    a = world["characters"]["a"]
    h = world["households"]["h1"]
    plan = LP.raise_plan(a, world, "a week at the coast")
    LP._estimate(world, plan, by=a, confidence=0.9)
    LP.set_stage(world, plan, "ready")
    HB.deposit_to_bucket(world, h, plan["id"], plan["estimate"]["total"])
    for cid in ("a", "b", "k"):
        LP.on_start(world["characters"][cid], world, {"plan_id": plan["id"]})
    assert [x[0] for x in sent] == ["a", "b", "k"] and all(x[1] == "vacation" and x[2] == 7 * 1440 for x in sent)


def test_one_adult_decides_at_once(world, monkeypatch):
    from systems import formal_suggestions as FS, bg_llm
    h = world["households"]["h1"]
    h["members"] = ["a", "k"]
    monkeypatch.setattr(bg_llm, "submit", lambda key, fn, req: True)
    monkeypatch.setattr(bg_llm, "take", lambda key: (True, {"choice": "keep", "why": "fine"}))
    s = FS.raise_suggestion(world["characters"]["a"], world, "the budget")
    assert s["meeting"]["now"] and not world["characters"]["a"]["dated_plans"]
    FS.sweep(world)
    assert s["status"] == "decided"
