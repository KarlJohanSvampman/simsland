"""Distress -> picking up smoking/drinking (and where to get it) -> having one when carrying it."""
import os
import random
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from systems import coping as CP


def _world():
    return {"tick": 1000, "sim_time": 100000.0, "characters": {}, "households": {"h": {"members": ["m"]}},
            "definitions": {"mental_health_templates": {"depression": {"severity": 8}},
                            "item_templates": {"cigarette_pack": {"name": "Pack of Cigarettes", "addiction_type": "cigarettes"}},
                            "venue_templates": {"convenience_store": {"name": "Convenience store", "products": [
                                {"item_template": "cigarette_pack", "price": 12, "min_age": 18}]}}},
            "venues": {"v1": {"id": "v1", "template": "convenience_store", "name": "Corner Shop", "kind": "building",
                              "entrance": {"x": 3, "y": 3}}}}


def _margaret(w, **kw):
    c = {"id": "m", "name": "Margaret Moore", "age": 45, "household_id": "h", "mental_health": ["depression"],
         "stress": 65, "traits": [], "x": 0, "y": 0,
         "lt_needs": {"romance": {"frustration": 0.8}, "intimacy": {"frustration": 0.9}, "nature": {"frustration": 0.6}}}
    c.update(kw)
    w["characters"]["m"] = c
    return c


def test_distress_and_susceptibility():
    w = _world()
    c = _margaret(w)
    assert CP.distress(c, w) >= 0.7
    assert CP.susceptibility(c, w) == 0.5
    assert CP.susceptibility(_margaret(w, traits=["disciplined", "devout"]), w) < 0.2


def test_picks_up_a_habit_eventually():
    w = _world()
    c = _margaret(w)
    rng = random.Random(4)
    for _ in range(12 * 30):                                  # a month of sweeps
        if CP.maybe_start(c, w, rng):
            break
    assert c.get("addictions")                                # on the one addictions list (picked up)
    key = next(iter(c["addictions"]))
    assert c["addictions"][key].get("picked_up_tick") is not None
    assert key in ("cigarettes", "alcohol")
    if key == "cigarettes":
        get = [i for i in c["active_intentions"] if i["type"] == "get_cigarettes"][0]
        assert "visit_place | Corner Shop | Pack of Cigarettes" in get["reason"]
    assert c["wants"]


def test_minor_and_content_never_start():
    w = _world()
    kid = _margaret(w, age=15)
    assert all(CP.maybe_start(kid, w, random.Random(i)) is None for i in range(200))
    w2 = _world()
    calm = _margaret(w2, mental_health=[], stress=10, lt_needs={})
    assert all(CP.maybe_start(calm, w2, random.Random(i)) is None for i in range(200))


def test_carrying_it_means_having_one():
    w = _world()
    c = _margaret(w, addictions={"cigarettes": {"usages": 0, "picked_up_tick": 0}},
                  inventory=[{"id": "it1", "template_id": "cigarette_pack", "name": "Pack of Cigarettes"}],
                  active_intentions=[{"type": "get_cigarettes"}])
    CP.restock(c, w)
    assert not any(i["type"] == "get_cigarettes" for i in c["active_intentions"])
    assert CP.maybe_use(c, w) == "cigarettes"
    use = [i for i in c["active_intentions"] if i["type"] == "have_a_smoke"][0]
    assert "consume | Pack of Cigarettes" in use["reason"]
    assert CP.maybe_use(c, w) is None                          # one at a time
    c["active_intentions"] = []
    c["addictions"] = {"cigarettes": {"last_used_sim_time": w["sim_time"] - 600, "usages": 3}}
    assert CP.maybe_use(c, w) is None                          # just had one


def test_activity_habits_left_alone():
    w = _world()
    c = _margaret(w, habits={"use_toilet@12": 2.0, "socialize@22": 8.1, "cigarettes": {"since": 0}})
    assert CP.uses(c) == set()                                  # activity habits aren't substances
    CP._migrate(c, w)
    assert c["habits"] == {"use_toilet@12": 2.0, "socialize@22": 8.1}
    assert c["addictions"]["cigarettes"]["picked_up_tick"] == 0 and "substance_habits" not in c
    CP.sweep(w)                                                # no errors on a real-shaped character
