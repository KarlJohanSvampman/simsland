"""Cupboards that change reach the replica; bedrooms are assigned from the floorplan's rooms; an examine is a thought
(2026-12-16)."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

# containers note what changed; the tick's dirty set picks it up
import systems.containers as CT
CT.take_changed()
cab = {"id": "prop_cab", "template": "cabinet", "items": [], "capacity": 10, "accepted_categories": []}
CT.add_to_container(cab, {"id": "it1", "template_id": "hammer", "category": "tools"})
CT.remove_from_container(cab, "it1")
assert CT.take_changed() == {"prop_cab"} and CT.take_changed() == set()
import sim_loop
w = {"props": [cab], "characters": {}, "placed_items": {}}
CT.add_to_container(cab, {"id": "it2", "template_id": "hammer", "category": "tools"})
d = sim_loop.collect_dirty(w)
assert "prop_cab" in d["props"], d

# bedrooms: the building carries no rooms; they come from the floorplan, and a room with a bed counts
from systems.building_manager import build_world_geometry
w = {"tick": 1, "buildings": [{"id": "home", "template": "starter_house", "x": 25, "y": 0, "rotation": 0,
                               "owner_household_id": "hh"}], "characters": {}, "households": {}, "props": [],
     "placed_items": {}}
build_world_geometry("default", w)


def P(i, a):
    return {"id": i, "name": i, "age": a, "household_id": "hh", "relationships": {}}


w["characters"] = {k: P(k, a) for k, a in (("mom", 36), ("dad", 37), ("kid", 9))}
w["characters"]["mom"]["relationships"]["dad"] = {"labels": ["spouse"]}
w["characters"]["dad"]["relationships"]["mom"] = {"labels": ["spouse"]}
w["households"] = {"hh": {"id": "hh", "home_id": "home", "building_ids": ["home"], "members": ["mom", "dad", "kid"]}}
from systems.bedroom_assignment import tick_bedroom_assignments
tick_bedroom_assignments(w)
assert all(c.get("bedroom_id") for c in w["characters"].values()), {k: c.get("bedroom_id") for k, c in w["characters"].items()}
assert w["characters"]["mom"]["bedroom_id"] == w["characters"]["dad"]["bedroom_id"] == "bedroom_5"
print("all passed")

# front doors: one per way in, a building door record, locking the house turns them red (2026-12-16)
from systems import privacy as PV
PV._sync_doors(w)
fd = [i for i in w["placed_items"].values() if i.get("front_door_of") == "home"]
assert fd and len(w["buildings"][0]["doors"]) == len(fd), (fd, w["buildings"][0].get("doors"))
import systems.personal_items as PI
PI.has_key_for = lambda c, h: True
PI._resolve_home_building_id = lambda c, world: "home"
assert PI.lock_home(w["characters"]["mom"], w)                  # had nothing to lock before
PV._sync_doors(w)
assert all(i["object_type"] == "door_locked" for i in fd)
PI.unlock_home(w["characters"]["mom"], w)
PV._sync_doors(w)
assert all(i["object_type"] == "door" for i in fd)
w["buildings"][0].pop("doors")                                  # buildings unsaved: the record comes back
PV._sync_doors(w)
assert len(w["buildings"][0]["doors"]) == len(fd) and len([i for i in w["placed_items"].values()
                                                             if i.get("front_door_of")]) == len(fd)
print("front doors ok")
