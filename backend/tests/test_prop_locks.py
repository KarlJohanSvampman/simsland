"""Personal storage: a wardrobe that holds the closet, a safe with a combination, keys, access given and taken back,
a code caught by watching."""
import json
import os
import random
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
DEFS = json.load(open(os.path.join(os.path.dirname(__file__), "..", "..", "simulations", "default", "definitions.json")))
from systems import prop_locks as L
from systems import wardrobe as WR


def world():
    return {"tick": 5000, "definitions": {"item_templates": DEFS["item_templates"], "prop_templates": DEFS["prop_templates"]},
            "calendar": {"year": 2026, "month": 12, "day": 17, "hour": 12, "minute": 0, "minute_of_day": 720},
            "characters": {}, "households": {"h": {"id": "h", "name": "Carters", "members": ["mom", "dad", "kid"],
                                                   "home_id": "house", "building_ids": ["house"]}},
            "props": [], "placed_items": {}, "buildings": []}


def char(cid, name, age, **kw):
    c = {"id": cid, "name": name, "age": age, "sex": "male", "household_id": "h", "building_id": "house", "x": 1, "y": 1,
         "inventory": [], "relationships": {}}
    c.update(kw)
    return c


def knows(c, t):
    return any(t in k for k in (c.get("cognition") or {}).get("staged_knowledge") or [])


w = world()
mom = char("mom", "Rebecca Carter", 34, sex="female", relationships={"dad": {"labels": ["spouse"]}})
dad = char("dad", "Anthony Carter", 36, relationships={"mom": {"kinship": "spouse", "labels": ["spouse"]}})
kid = char("kid", "Christopher Carter", 9)
w["characters"] = {"mom": mom, "dad": dad, "kid": kid}

# placement: stand-ins for the floorplan (systems/home_stock.add_furniture)
import systems.home_stock as HS
def fake_add(world, household, template, rooms):
    p = {"id": f"prop_{template}_{len(world['props'])}", "template": template, "x": 3, "y": 3, "building_id": "house",
         "household_id": household["id"], "room_id": rooms[0], "storage": DEFS["prop_templates"][template].get("storage")}
    world["props"].append(p)
    return p
HS.add_furniture = fake_add
for c in (mom, dad, kid):
    c["bedroom_id"] = "bedroom_5" if c is not kid else "dining_room_1"
L.furnish_all(w)
wr = {L.owner_of(p): p for p in w["props"] if (p.get("personal") or {}).get("kind") == "wardrobe"}
assert set(wr) == {"mom", "dad", "kid"} and wr["kid"]["template"] == "chest_of_drawers"
safe = next(p for p in w["props"] if p["template"] == "safe")
assert L.owner_of(safe) == "dad" and L.is_locked(safe) and len(safe["lock"]["code"]) == 4
assert L.knows_code(mom, safe) and not L.knows_code(kid, safe)          # the spouse knows it, the child doesn't
# the wardrobe IS the closet
assert wr["mom"]["items"] is mom["closet"] and len(mom["closet"]) > 5
WR.dress(w, mom)
assert wr["mom"]["items"] is mom["closet"]
print("furnish ok")

# the safe: the child can't get in; told the code, can
from systems import storage_use as SU
assert SU.open_storage(kid, w, safe) is None and knows(kid, "don't know the combination")
assert SU.open_storage(dad, w, safe) is not None
assert L.route(dad, w, "give_access", {"target": "kid", "about": "my safe"})
assert L.knows_code(kid, safe) and SU.open_storage(kid, w, safe) is not None
# taken back: a new code, the child's is stale, the wife's is updated
old = safe["lock"]["code"]
L.route(dad, w, "revoke_access", {"target": "kid", "about": "the safe"})
assert safe["lock"]["code"] != old and not L.knows_code(kid, safe) and L.knows_code(mom, safe)
print("safe ok")

# a key lock on one's own wardrobe; a key given and taken back
assert not L.route(kid, w, "fit_lock", {"target": wr["mom"]["id"]})       # not theirs
assert L.route(mom, w, "fit_lock", {"target": wr["mom"]["id"]})
assert L.is_locked(wr["mom"]) and L.has_key(mom, wr["mom"]) and not L.has_key(dad, wr["mom"])
assert not L.may_open(dad, w, wr["mom"])
L.route(mom, w, "give_access", {"target": "dad", "about": "my wardrobe"})
assert L.may_open(dad, w, wr["mom"])
L.route(mom, w, "revoke_access", {"target": "Anthony", "about": "my wardrobe"})
assert not L.may_open(dad, w, wr["mom"], tell=False)
L.route(mom, w, "unlock_storage", {"target": wr["mom"]["id"]})
assert not L.is_locked(wr["mom"]) and L.may_open(dad, w, wr["mom"])
print("key ok")

# how it reads in a turn
assert L.prop_label_for(kid, w, safe) == "Anthony's safe (locked -- combination lock)"
assert "code" in L.owned_line(dad, w) and "Rebecca can get in too" in L.owned_line(dad, w)
print("labels ok")

# watching someone open it: a chance at the code
random.seed(1)
from systems import intel
assert L.may_open(dad, w, safe)
p = {"id": "proto", "entries": []}
caught = False
for i in range(30):
    dad["_opened_lock"] = {"prop_id": safe["id"], "tick": w["tick"]}
    p.pop("_lock_rolled", None)
    L.spy_on_code(w, kid, dad, p, 1)
    if L.knows_code(kid, safe):
        caught = True
        break
    w["tick"] += 1
assert caught and any(s["kind"] == "safe_code" for s in kid["intel"]["secrets"])
print("all passed")

# spouses may be romantic; a parent and child, or siblings, may not
from systems import relationship_balance as RB
w5 = {"characters": {
    "a": {"id": "a", "age": 36, "relationships": {"b": {"kinship": "spouse"}, "k": {"kinship": "child"}}},
    "b": {"id": "b", "age": 34, "relationships": {"a": {"kinship": "spouse", "_no_romance": True}}},
    "k": {"id": "k", "age": 30, "relationships": {"a": {"kinship": "parent"}}}}}
RB.stamp_limits(w5)
assert not w5["characters"]["a"]["relationships"]["b"].get("_no_romance")
assert not w5["characters"]["b"]["relationships"]["a"].get("_no_romance")
assert w5["characters"]["a"]["relationships"]["k"].get("_no_romance")
print("spouses ok")
