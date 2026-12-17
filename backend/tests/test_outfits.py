"""Dressing for the occasion, a closet with options, a day's wear, and what others make of an outfit."""
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
DEFS = json.load(open(os.path.join(os.path.dirname(__file__), "..", "..", "simulations", "default", "definitions.json")))
from systems import outfits as O
from systems import wardrobe as WR


def world(day=16, minute=480):
    return {"tick": 100000 + day * 86400, "definitions": {"item_templates": DEFS["item_templates"]},
            "calendar": {"year": 2026, "month": 12, "day": day, "hour": minute // 60, "minute": minute % 60,
                         "minute_of_day": minute, "weekday": "wednesday"},
            "characters": {}, "households": {"h": {"id": "h", "members": ["a", "b"], "home_id": "house", "building_ids": ["house"]}},
            "placed_items": {}, "weather": {"temperature_c": 18}}


def person(cid, **kw):
    c = {"id": cid, "name": f"{cid.upper()} Person", "age": 35, "sex": "male", "household_id": "h", "building_id": "house",
         "occupation": "clerk", "employed": True, "job": {"title": "Administrative Clerk", "industry": "Administrative",
                                                            "physical_demand": 10, "social_demand": 50},
         "inventory": [], "traits": [], "self_confidence": 0.5}
    c.update(kw)
    return c


w = world()
a = person("a", style_sense=0.8)
b = person("b", style_sense=0.2, traits=["blunt"])
w["characters"] = {"a": a, "b": b}
WR.ensure_closet(w, a)
WR.ensure_closet(w, b)
tids = {i["template_id"] for i in a["closet"]}
assert {"sweatpants", "shirt_dress", "suit_trousers", "pyjama_bottoms"} <= tids, tids
assert tids & {"running_shoes", "gym_shoes"}

# pyjamas aren't for work; the options for a smart job are smart
WR.dress(w, a, sleep=True)
assert O.work_occasion(a) == "work_smart"
ok, why = O.fits(a, "work_smart")
assert not ok, why
opts = O.options(a, w, "work_smart")
assert opts and "dress shirt" in opts[0]["label"] and "suit trousers" in opts[0]["label"], opts
O.wear(a, w, opts[0], "work_smart", at_home=False)
assert O.fits(a, "work_smart")[0], O.fits(a, "work_smart")
# the gym
sport = O.options(a, w, "sport")[0]
assert "sweatpants" in sport["label"] and ("running shoes" in sport["label"] or "gym shoes" in sport["label"]), sport
print("occasions ok")

# at the door: a quick change
WR.dress(w, b, sleep=True)
O.on_departure(b, w, "gym")
assert O.fits(b, "sport")[0]
assert "changed into" in b["cognition"]["staged_knowledge"][-1]
print("departure ok")

# a choice to make, picked by letter or in words
O.offer(a, w, "formal", "the wedding", w["tick"] + 3000)
assert a["_outfit_choice"]["options"] and "change_outfit" in O.choice_line(a, w)
opt, occ = O.match_option(a, w, "B")
assert opt["id"] == "B" and occ == "formal"
opt, occ = O.match_option(a, w, "something comfy")
assert occ == "home" and opt
print("choice ok")

# a messy one leaves it on the floor; the laundry brings it back
import systems.litter as L
L.leave_chance = lambda c: 1.0
O.wear(b, w, O.options(b, w, "going_out")[0], "going_out", at_home=True)
floor = [i for i in w["placed_items"].values() if i.get("slot")]
assert floor and floor[0]["owner_id"] == "b", w["placed_items"]
WR.launder_closets(w, w["households"]["h"])
assert not [i for i in w["placed_items"].values() if i.get("slot")]
assert any(i["id"] == floor[0]["id"] and not i["dirty"] for i in b["closet"])
print("floor ok")

# a day's wear: once a day, dirty when due, washing wears it
w2 = world(17)
legs = a["worn"]["legs"]
WR.wear_day(w2, a)
WR.wear_day(w2, a)
assert legs["times_worn"] == 1 and legs["days_since_wash"] == 1 and not legs["dirty"]
assert a["worn"]["underwear"]["dirty"]
for d in (18, 19, 20):
    WR.wear_day(world(d), a)
assert legs["dirty"] and legs["condition"] < 1.0
from systems.clothing import launder_item
c0 = legs["condition"]
launder_item(legs)
assert not legs["dirty"] and legs["days_since_wash"] == 0 and legs["washes"] == 1 and legs["condition"] < c0
print("wear ok")

# the same thing day after day: teased; something new: complimented
for d in range(10, 16):
    b.setdefault("outfit_log", []).append({"day": f"2026-12-{d}", "sig": "tshirt_white|jeans_blue"})
b["worn"]["torso"] = dict(next(i for i in DEFS["item_templates"].items() if i[0] == "tshirt_white")[1], template_id="tshirt_white", id="t1", slot="torso")
b["worn"]["legs"] = dict(DEFS["item_templates"]["jeans_blue"], template_id="jeans_blue", id="j1", slot="legs")
b["outfit_log"].append({"day": "2026-12-16", "sig": "tshirt_white|jeans_blue"})
kind, text = O.notable(a, b, w)
assert kind == "tease" and "again" in text, (kind, text)
a["worn"]["torso"]["acquired_day"] = "2026-12-15"
a["worn"]["torso"]["times_worn"] = 1
b["style_sense"] = 0.5
kind, text = O.notable(b, a, w)
assert kind == "compliment" and "new" in text, (kind, text)
# said: it lands
before = a["self_confidence"]
O.on_speech({"character_id": "b", "target_id": "a", "utterance": "Hey, nice shirt! Is that new?"}, w)
assert a["self_confidence"] > before
before = b["self_confidence"]
O.on_speech({"character_id": "a", "target_id": "b", "utterance": "Same clothes again? Do you ever buy new clothes?"}, w)
assert b["self_confidence"] < before
print("all passed")

# change_outfit: an activity that ends with it on
w3 = world()
d = person("d", style_sense=0.6)
w3["characters"] = {"d": d}
WR.ensure_closet(w3, d)
WR.dress(w3, d, sleep=True)
opt = O.options(d, w3, "going_out")[0]
assert O.start_change(d, w3, opt, "going_out")
from systems.activities import execute_activity
for _ in range(3):
    execute_activity(d, w3, d["activity"])
w3["tick"] += O.CHANGE_MINUTES * 60 + 1
execute_activity(d, w3, d["activity"])
assert not (d.get("activity") or {}).get("type") == "change_outfit"
assert {i["id"] for i in d["worn"].values() if i} >= set(opt["items"]), (opt, d["worn"])

# the topic: c brings up other's outfit
from systems import conversation_topics as CT
e = person("e", style_sense=0.9, traits=["friendly", "kind"])
f = person("f", style_sense=0.5)
w4 = world()
w4["characters"] = {"e": e, "f": f}
WR.ensure_closet(w4, f)
O.wear(f, w4, O.options(f, w4, "formal")[0], "formal", at_home=False)
hit = CT.resolve(e, f, w4, "appearance.outfit_compliment")
assert hit and "sharp" in hit["subject"], hit
print("activity and topic ok")

# a top for school or going out is a shirt, not a vest or a sports top
for occ in ("school", "going_out", "errand", "work_casual"):
    for o in O.options(a, w, occ):
        tops = [i for i in a["closet"] + [v for v in a["worn"].values() if v] if i["id"] in o["items"] and i.get("slot") in O.TOPS]
        assert all(t["slot"] == "torso" for t in tops), (occ, o)
print("tops ok")
