"""What they feel and do comes from their own reasons (systems/build_up.py). Run: python -m pytest -q tests/test_no_dice.py"""
import os
import random
import sys

os.environ["COGNITION_MODE"] = "local"
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import sim_loop                                                # noqa: E402,F401
from systems import addictions as A, coping, crushes, investments, life_plans as LP, pending_decisions, requests, self_pity as SP, states as ST, temporary_separation as TS, work_attendance as WA  # noqa: E402
from systems.build_up import builds, leans, pick, taste        # noqa: E402
from test_self_pity import DEFS, wc                            # noqa: E402,F401


def test_it_builds_up_and_ebbs_away():
    c = {"id": "a"}
    assert [builds(c, "x", 0.4) for _ in range(5)] == [False, False, True, False, True]          # twice in five, as often as 0.4 says
    c = {"id": "a"}
    builds(c, "x", 0.9)
    for _ in range(8):
        builds(c, "x", 0)
    assert not c["_building"] and leans(0.5) and not leans(0.49) and pick("abc", [1, 3, 3]) == "b"
    assert taste(c, "tea", "abcdef") == taste(c, "tea", "abcdef") and len({taste({"id": str(i)}, "tea", "abcdef") for i in range(40)}) == 6
    for i in range(200):
        builds(c, f"k{i}", 0.1)
    assert len(c["_building"]) == 80


def test_the_hourly_look_includes_what_being_low_leads_to(wc, monkeypatch):
    w, a, b = wc
    w["households"][a["household_id"]]["members"] = [a["id"], b["id"]]
    b["household_id"], b["building_id"] = a["household_id"], a.get("building_id")
    a["self_pity"] = {"level": 90.0, "at": w["tick"], "log": []}
    asked = []
    monkeypatch.setattr(SP, "seek", lambda c, *_, **k: asked.append(c["id"]))
    monkeypatch.setattr(coping, "maybe_start", lambda c, *_: asked.append("coping") if c is a else None)
    ST.hour(a, w)
    ST.hour(a, w)
    assert asked.count(a["id"]) == 1 and asked.count("coping") == 2                              # help: once a day
    assert any(i["intention"] == "offer_counsel" for i in b["social_intentions"])
    a["self_pity"].update(level=20.0, sought=-10 ** 9)
    ST.hour(a, w)
    assert asked.count(a["id"]) == 1


def test_somebody_notices_drinking_because_they_were_there(wc):
    w, a, b = wc
    w["definitions"]["addiction_templates"] = DEFS["addiction_templates"]
    h = w["households"][a["household_id"]]
    h["members"], b["household_id"] = [a["id"], b["id"]], a["household_id"]
    a["building_id"] = b["building_id"] = "home"
    a["addictions"] = {"alcohol": {"usages": 40, "last_used_sim_time": None}}
    b["building_id"] = "elsewhere"
    for _ in range(6):
        A.record_usage(a, "alcohol", w)
    assert not b.get("_seen_using") and not b.get("detective_stories")
    b["building_id"] = "home"
    for _ in range(4):
        A.record_usage(a, "alcohol", w)
    assert any("substance_abuse" in str(s) for s in b["detective_stories"].values())


def test_crush_grows_from_attraction(wc):
    w, a, b = wc
    a["relationships"] = {b["id"]: {"attraction": 90, "romantic_interest": 60}}
    days = 0
    while not a.get("crushes") and days < 60:
        crushes.maybe_form_crush(a, w)
        days += 1
    assert 5 <= days <= 16 and a["crushes"][0]["is_secret"]
    a.update(crushes=[], _building={})
    a["relationships"][b["id"]].update(attraction=30, romantic_interest=5)
    for _ in range(60):
        crushes.maybe_form_crush(a, w)
    assert not a["crushes"]


def test_choices_follow_who_they_are(wc, monkeypatch):
    w, a, b = wc
    a["traits"], b["traits"] = ["stubborn", "rebellious"], ["polite", "loyal"]
    same = {requests.decide(a, b, "do the dishes", None, w)[0] for _ in range(20)} | set()
    assert len(same) == 1 and requests.decide(b, a, "do the dishes", None, w)[0] == "comply"
    monkeypatch.setattr(WA, "stay_home_chance", lambda *_: (0.45, "a cold", "sick"))
    assert WA.decide(a, w, {"kind": "work", "date": "x"}) is None
    a["traits"], b["traits"] = ["reckless", "greedy"], ["cautious", "anxious"]
    assert investments._nerve(a) == 2 and investments._nerve(b) == -2


def test_they_go_home_later_the_angrier_they_are(wc, monkeypatch):
    w, a, b = wc
    monkeypatch.setattr(TS, "tag_dramatic_memory", lambda *_, **k: None)
    w["households"][a["household_id"]]["members"] = [a["id"], b["id"]]

    def days(resentment):
        a["_building"], a["relationships"] = {}, {b["id"]: {"resentment": resentment}}
        a["temporary_residence"] = {"host_id": None, "origin_building_id": "home", "started_tick": w["tick"]}
        n = 0
        while a["temporary_residence"] and n < 60:
            n, w["tick"] = n + 1, w["tick"] + 86400
            fn = getattr(TS, "tick_temporary_separation", None) or getattr(TS, "maybe_reconcile", None) or next(getattr(TS, k) for k in dir(TS) if "return" in k or "check" in k)
            fn(a, w)
        return n
    assert days(0) < days(90) < 60


def test_a_household_wants_what_it_misses(wc):
    w, a, _ = wc
    w["definitions"]["life_plan_templates"] = DEFS["life_plan_templates"]
    h = w["households"][a["household_id"]]
    a.update(stress=90, lt_needs={"play": {"frustration": 0.9}})
    assert max(LP.wishes(w, h), key=lambda x: x[0])[3]["key"] == "vacation"
    a.update(stress=0, lt_needs={"nature": {"frustration": 0.9}}, traits=["outdoorsy"])
    assert max(LP.wishes(w, h), key=lambda x: x[0])[3]["key"] == "camping"


def test_nobody_quarrels_out_of_nothing():
    from core.flow import JOBS
    assert not hasattr(sim_loop, "maybe_generate_shared_event") and not any("coping_habit" in str(j) for j in JOBS)
    assert random and pending_decisions


def test_what_they_say_to_the_police_comes_from_how_they_feel():
    from systems.police_report import _victim_says, _witness_says
    w = {"characters": {"a": {"id": "a", "name": "A", "household_id": "h"}, "b": {"id": "b", "name": "B", "household_id": "x"}}}
    a, b = w["characters"]["a"], w["characters"]["b"]

    def says(rel):
        b["relationships"] = {"a": rel}
        return {_victim_says(w, b, a, "money", random.Random(i), {"id": "i"})[0] for i in range(20)}
    assert says({"fear": 80}) == {"frightened"} and says({}) == {"presses"}
    b["household_id"] = "h"
    assert says({"friendship": 60}) == {"declines"}
    assert {_witness_says(w, b, a, b, "money", random.Random(i))[0] for i in range(20)} == {"evasive"}
