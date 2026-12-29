"""Homes have their things (where kept, whose, common use), the household roster, and what an activity needs is fetched
first and afterwards put back or left out (the user, 2026-12-15). Run: python tests/test_home_items.py"""
import json
import os
import random
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import brain.cognition_scheduler as CS
told = []
CS.wake_character = lambda c, w, kind, data=None, **k: told.append((c["id"], kind, data))

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
DEFS = json.load(open(os.path.join(ROOT, "simulations", "default", "definitions.json")))

from systems.building_manager import build_world_geometry
w = {"tick": 100, "buildings": [{"id": "home", "template": "starter_house", "x": 25, "y": 0, "rotation": 0,
                                 "owner_household_id": "hh"}], "characters": {}, "households": {}, "props": [],
     "placed_items": {}}
build_world_geometry("default", w)


def P(i, name, age, bedroom, **kw):
    c = {"id": i, "name": name, "first_name": name.split()[0], "age": age, "household_id": "hh", "building_id": "home",
         "x": 30, "y": 5, "bedroom_id": bedroom, "inventory": [], "hobbies": [], "traits": []}
    c.update(kw)
    return c


mom = P("mom", "Rebecca Carter", 36, "bedroom_5", hobbies=["painting"], traits=["organized"])
dad = P("dad", "Anthony Carter", 36, "bedroom_5")
kid = P("kid", "Alexander Carter", 6, "dining_room_1")
w["characters"] = {c["id"]: c for c in (mom, dad, kid)}
hh = {"id": "hh", "name": "The Carter Household", "home_id": "home", "building_ids": ["home"],
      "members": ["mom", "dad", "kid"], "storage": {"resources": [{"resource_type": "FOOD_CARB", "template_id": "rice",
                                                                  "quantity": 41}]}}
w["households"] = {"hh": hh}

from systems import home_stock as HS, household_roster as HR, item_fetch as IF
n = HS.stock(w, hh)
assert n > 60 and HS.stock(w, hh) == 0, n                     # once
props = w["props"]
added = {p["template"]: p for p in props if p.get("added_by") == "home_stock"}
assert {"toy_box", "bathroom_cabinet", "cabinet"} <= set(added), added.keys()
bc = added["bathroom_cabinet"]
brushes = {i.get("owner_id") for i in bc["items"] if i["template_id"] == "toothbrush"}
loose_brushes = {i.get("owner_id") for i in w["placed_items"].values()
                 if i.get("template_id") == "toothbrush" and "restroom" in str(i.get("room_id"))}
assert brushes | loose_brushes == {"mom", "dad", "kid"}, (brushes, loose_brushes)   # three, not one stack
assert len([i for i in bc["items"] if i["template_id"] == "toothbrush"]) == len(brushes)
assert all(i.get("owner_id") == "kid" and i["category"] == "toys" for i in added["toy_box"]["items"])
assert any(i["template_id"] == "vacuum_cleaner" and i.get("shared") for i in added["cabinet"]["items"])
assert all(i.get("template_id") != "first_aid_kit" for i in added["toy_box"]["items"])
assert [i["template_id"] for i in mom["inventory"]] == ["house_key"] and not kid["inventory"]
assert all(len(c.get("closet") or []) > 5 for c in (mom, dad, kid))
loose = [i for i in w["placed_items"].values() if i.get("kept_here")]
assert all(i.get("room_id") for i in loose)

# the roster: rooms, the furniture it's in, owner or common use; a thing on the table; the closet; the pantry
r = HR.roster(w, hh)
vac = next(x for x in r["rows"] if x["template_id"] == "vacuum_cleaner")
assert vac["common"] and vac["where"] == "storage" and vac["container"] and vac["room"] == "laundry", vac
assert any(x["where"] == "closet" and x["owner"] == "Rebecca Carter" for x in r["rows"])
assert any(x["where"] == "pantry" and x["quantity"] == 41 for x in r["rows"])
assert any(x["where"] == "kept" and x["room"] == "restroom" for x in r["rows"])
assert r["counts"]["by_owner"].get("Alexander Carter", 0) >= 3
from systems.agreements import things_lying_around
assert not things_lying_around(w, mom), "things kept loose where they belong aren't lying around"

# brushing teeth: the toothbrush is fetched from the bathroom cabinet first -- their own, not the kid's
import systems.navigation as NV, systems.movement as MV
NV.plan_character_route = lambda world, c, x, y: c.update(_dest=(x, y)) or True
MV.start_moving = lambda c, world: c.update(x=c["_dest"][0], y=c["_dest"][1], is_moving=False)
import systems.occupancy as OC
OC.interrupt_activity = lambda c, world, reason=None, outcome=None: c.update(activity=None, _ended=(reason, outcome))
assert IF.prepare(mom, w, "brush_teeth") == "fetching"
task = mom["activity_queue"][0]
assert task["type"] == "retrieve_item" and task["status"] == "active"
for _ in range(5):
    if (mom.get("activity") or {}).get("type") != "retrieve_item":
        break                                             # got it: on to brushing them
    IF.execute(mom, w, mom["activity"])
held = [i for i in mom["inventory"] if i["template_id"] == "toothbrush"]
assert held and held[0]["owner_id"] == "mom" and held[0]["location"] == "held", mom["inventory"]
assert not any(t["status"] == "pending" for t in mom["activity_queue"]), mom["activity_queue"]
assert not any(i["template_id"] == "toothbrush" and i.get("owner_id") == "mom" for i in bc["items"])

# no paint set of your own and none for everyone: you can't paint (the mom's isn't the kid's)
assert IF.prepare(kid, w, "paint") == "missing" and "can't paint" in told[-1][2]["line"]

# afterwards: the tidy (organized) puts it back; the messy leave it out where they are
IF.on_activity_finished({"character_id": "mom", "activity_type": "brush_teeth"}, w, rng=random.Random(1))
back = [t for t in mom["activity_queue"] if t["type"] == "return_item"]
assert back and back[-1]["params"]["container_id"] == bc["id"]
mom["activity"] = {"type": "return_item", "is_return": True, "item_id": held[0]["id"], "container_id": bc["id"],
                   "phase_started_tick": w["tick"]}
IF.execute(mom, w, mom["activity"])
assert any(i["id"] == held[0]["id"] for i in bc["items"]) and not any(i["id"] == held[0]["id"] for i in mom["inventory"])

kid["traits"] = ["lazy"]
kid["inventory"].append({"id": "tb_k", "template_id": "toothbrush", "name": "Toothbrush", "owner_id": "kid",
                         "location": "held", "_fetched": {"for": "brush_teeth", "from": {"container_id": bc["id"]}}})
kid["_building"] = {"leaves_out": 0.5}
import systems.litter as LT
LT._near_surface = lambda c, world: None
IF.on_activity_finished({"character_id": "kid", "activity_type": "brush_teeth"}, w, rng=random.Random(3))  # 0.24 < 0.7: left out
assert "tb_k" in w["placed_items"] and w["placed_items"]["tb_k"]["left_by"] == "kid"
print("all passed")

# ── marked stocked, but the home lost it (2026-12-16: the simulation's props were never stocked) -> stocked again ──
hh2 = w["households"]["hh"]
for p in [p for p in w["props"] if p.get("added_by") == "home_stock"]:
    w["props"].remove(p)
for p in w["props"]:
    if p.get("items"):
        p["items"] = [i for i in p["items"] if not i.get("home_stock")]
for k in [k for k, i in w["placed_items"].items() if i.get("home_stock") or i.get("kept_here")]:
    del w["placed_items"][k]
assert hh2["_home_stocked"] and not HS._stock_present(w, hh2)
n2 = HS.stock(w, hh2)
assert n2 > 40 and HS._stock_present(w, hh2) and HS.stock(w, hh2) == 0, n2
assert sum(1 for i in mom["inventory"] if i["template_id"] == "house_key") == 1      # keys not doubled

# ── brushing teeth through "interact" with the sink fetches the toothbrush first ──
import systems.action_router as AR
sink = next((p for p in w["props"] if p.get("building_id") == "home" and
             any(a.get("interaction") == "brush_teeth" for a in p.get("anchors") or [])), None)
if sink:
    dad["activity"] = None
    dad["activity_queue"] = []
    dad["inventory"] = [i for i in dad["inventory"] if i.get("template_id") != "toothbrush"]
    AR._route_interact(dad, w, {"type": "interact", "target": sink["id"], "interaction": "brush_teeth"},
                       w["definitions"])
    q = dad.get("activity_queue") or []
    assert any(t["type"] == "retrieve_item" and t["params"].get("template_id") == "toothbrush" for t in q), q
    beg = next(t for t in q if t["type"] == "begin_activity")
    assert beg["params"]["action"]["interaction"] == "brush_teeth"
    print("interact fetch ok")
print("restock ok")
