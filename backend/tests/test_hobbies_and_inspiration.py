"""Hobbies meet the weekly needs (systems/hobby_time.py) and what inspires someone (systems/inspiration.py).
Run: python -m pytest -q tests/test_hobbies_and_inspiration.py"""
import json
import os
import random
import sys

os.environ["COGNITION_MODE"] = "local"
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import pytest                                                  # noqa: E402

from house_world import make_world                             # noqa: E402
from systems.schema_defaults import ensure_world_defaults      # noqa: E402
from systems import hobby_time as HT, inspiration as IN, lt_needs as LT, mind_review as MR   # noqa: E402
from brain import intentions as BI                             # noqa: E402

DEFS = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "../../simulations/default/definitions.json")))
T = 5_000_000


@pytest.fixture
def wc():
    w = make_world()
    w["tick"] = T
    ensure_world_defaults(w)
    w["definitions"] = dict(w.get("definitions") or {}, hobby_templates=DEFS["hobby_templates"])
    w["calendar"] = {"hour": 14, "minute": 0, "weekday": "Saturday"}
    BI.set_current_tick(T)
    MR.use_world(w)
    c = w["characters"]["joseph"]
    c.update(age=40, age_group="adult", active_intentions=[], memories=[], traits=[], personality_traits=[], activity=None, is_moving=False,
             employed=False, stress=0, mood=None, grievances=[], inspiration={"sources": ["solitude"], "level": 50, "from": None})
    c.setdefault("body", {}).update(fatigue=10, hunger=0, bladder=0)
    for k in ("off_grid", "travel_state", "conversation", "intoxication_state"):
        c.pop(k, None)
    return w, c


def _need(c, *needs, f=0.9):
    c["lt_needs"] = {n: {"points": 50, "frustration": f, "last_satisfied_tick": 1, "week_count": 0, "phase_offset_ticks": 0} for n in needs}


def test_more_often_than_not_but_not_always(wc):
    w, c = wc
    c["hobbies"] = ["guitar"]
    _need(c, "creative", "exercise")
    n = {}
    for lv in (0, 50, 100):
        c["inspiration"]["level"] = lv
        hits = 0
        for i in range(2000):
            c["_hobby_choice"] = {}
            hits += HT.choose(c, w, "creative", random.Random(i)) == "guitar"
        n[lv] = hits / 2000
    assert 0.5 < n[0] < 0.6 < n[50] < 0.75 < n[100] < 0.9, n
    assert HT.choose(c, w, "exercise") is None                  # the guitar is no exercise


def test_the_wish_names_the_hobby_and_keeps_to_it(wc):
    w, c = wc
    c["hobbies"] = ["guitar"]
    _need(c, "creative")
    c["_hobby_choice"] = {"creative": {"tick": T, "hobby": "guitar"}}
    LT.generate_lt_need_intentions(c, w)
    assert "You feel like guitar, your hobby" in c["active_intentions"][0]["reason"]
    assert all(HT.choose(c, w, "creative", random.Random(i)) == "guitar" for i in range(20))


def test_at_home_done_and_counted(wc):
    from systems.privacy import home_building
    w, c = wc
    c["hobbies"] = ["dance_fitness"]
    c["building_id"] = home_building(w, c)
    _need(c, "creative", "exercise")
    c["_hobby_choice"] = {"exercise": {"tick": T, "hobby": "dance_fitness"}}
    LT.generate_lt_need_intentions(c, w)
    c["activity"] = {"type": "wait", "state": {}}                # only passing the time
    HT.sweep(w)
    act = c["activity"]
    assert act["type"] == "do_hobby" and act["hobby"] == "dance_fitness" and act["duration"] >= 40 * 60, act
    LT.satisfy_from_activity(c, w, act, "do_hobby")
    assert c["lt_needs"]["exercise"]["frustration"] < 0.6 and c["lt_needs"]["creative"]["frustration"] < 0.6   # both of its needs
    assert "dance" in c["memories"][-1]["text"] and "exercise" not in c["_hobby_choice"]


def test_not_when_something_matters_more(wc):
    from systems.privacy import home_building
    w, c = wc
    c["hobbies"] = ["dance_fitness"]
    c["building_id"] = home_building(w, c)
    assert HT._free(c, w)
    for change in ({"activity": {"type": "eat_meal"}}, {"off_grid": True}, {"body": {"fatigue": 90}},
                   {"active_intentions": [{"type": "use_toilet", "category": "survival", "priority": 97}]}):
        assert not HT._free(dict(c, **change), w), change
    w["calendar"]["hour"] = 3
    assert not HT.start(c, w, "dance_fitness")


def test_out_for_it_and_back(wc, monkeypatch):
    import systems.offgrid as OG
    w, c = wc
    c["hobbies"] = ["hiking"]
    _need(c, "nature", "exercise")
    sent = []
    monkeypatch.setattr(OG, "send_offgrid", lambda ch, world, reason, minutes: sent.append((reason, minutes)) or True)
    assert HT.start(c, w, "hiking") and sent[0][0] == "leisure"
    assert not HT.start(c, w, "hiking")                         # not twice in a day
    HT.on_returned({"character_id": c["id"], "reason": "leisure"}, w)
    assert c["lt_needs"]["nature"]["frustration"] < 0.6 and c["lt_needs"]["exercise"]["frustration"] < 0.9
    assert "hiking" in c["memories"][-1]["text"] and "_hobby_trip" not in c


def test_who_can_do_what(wc):
    w, c = wc
    assert HT.where(c, w, "american_football") is None           # takes a team: their club
    assert HT.where(c, w, "gardening") is None                   # no garden in the house
    kid = dict(c, age=9, age_group="child", hobbies=["hiking", "poker", "boardgames", "hunting"])
    assert HT.where(kid, w, "hiking") is None                    # not out on their own
    assert HT.hobbies_for(kid, w, "play") == ["boardgames"] and HT.hobbies_for(kid, w, "nature") == ["hiking"]


def test_the_gym_and_the_band_count(wc):
    w, c = wc
    _need(c, "exercise", "creative")
    HT.on_returned({"character_id": c["id"], "reason": "gym"}, w)
    HT.on_returned({"character_id": c["id"], "reason": "leisure:band"}, w)
    assert c["lt_needs"]["exercise"]["frustration"] < 0.9 and c["lt_needs"]["creative"]["frustration"] < 0.6
    LT.satisfy_from_activity(c, w, {"duration": 600}, "sing_karaoke")
    assert c["lt_needs"]["creative"]["frustration"] < 0.2


def test_the_director_can_exclude_a_hobby_from_a_need(wc):
    w, c = wc
    c["hobbies"] = ["dance_fitness"]
    _need(c, "creative", "exercise")
    LT.generate_lt_need_intentions(c, w)
    ways = next(i for i in MR.view(c, w)["intentions"] if i["key"] == "creative_outlet|")["need"]["ways"]
    assert ways[0] == {"id": "hobby:dance_fitness", "label": "dance fitness (hobby)", "out": False}
    MR.review(c, w, "intention", "creative_outlet|", "disapprove", ways=["hobby:dance_fitness"], when="never")
    assert all(HT.choose(c, w, "creative", random.Random(i)) is None for i in range(20))
    HT.finished(c, w, "dance_fitness", "")
    assert c["lt_needs"]["creative"]["frustration"] == 0.9 and c["lt_needs"]["exercise"]["frustration"] < 0.9


def test_inspiration_comes_and_goes(wc, monkeypatch):
    w, c = wc
    there = {"on": True}
    monkeypatch.setattr(IN, "_present", lambda ch, world, s: there["on"])
    for _ in range(240):                                         # two hours of what does it for them
        IN.tick(c, w)
    high = IN.level(c)
    assert high > 75 and "You feel inspired -- time alone" in IN.say(c)
    there["on"] = False
    for _ in range(480):
        IN.tick(c, w)
    assert IN.level(c) < 35 and "what usually does it is time alone" in IN.say(c)
    c["intoxication_state"] = {"alcohol_level": 0.5, "drug_level": 0.3}
    assert IN.level(c) == pytest.approx(c["inspiration"]["level"] + 20)
    assert IN.level(dict(c, age=16)) == c["inspiration"]["level"]


def test_hardship_and_longing_as_sources(wc):
    w, c = wc
    assert not IN._present(c, w, "hardship") and IN._present(dict(c, stress=80), w, "hardship")
    assert IN._present(dict(c, mood={"polarity": "negative"}), w, "hardship")
    _need(c, "romance", f=0.8)
    assert IN._present(c, w, "longing")
    c["libido_state"] = {"last_release_tick": T - 600}
    assert IN._present(c, w, "release")


def test_young_people_have_no_adult_sources(wc):
    w, c = wc
    for i in range(300):
        k = {"id": f"kid{i}", "age": 15, "traits": ["romantic", "flirtatious"]}
        assert not set(IN.of(k)["sources"]) & IN.ADULT
    k = {"id": "k", "age": 15}
    IN.set_sources(k, ["release", "longing", "nature"])
    assert k["inspiration"]["sources"] == ["nature"] and not IN.ADULT & set(IN.view(k)["all"])
    k["inspiration"]["sources"] = ["longing"]                    # however it got there
    IN.tick(k, w)
    assert k["inspiration"]["level"] < 55 and k["inspiration"].get("from") is None


def test_persona_edits_the_sources(wc):
    from systems import personality_profile as PP
    w, c = wc
    v = PP.update(c, w, {"inspiration_sources": ["hardship", "company", "nonsense"]})
    assert v["inspiration"]["sources"] == ["hardship", "company"]
