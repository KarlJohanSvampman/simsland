"""Hands are limited; small things go in pockets, big ones in the hands; the carried pile respects size."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from systems import hands as H
from systems.personal_items import pick_up_item, give_item


def item(iid, size, **kw):
    return {"id": iid, "template_id": iid, "name": iid.replace("_", " "), "size": size, **kw}


def world(*items):
    return {"tick": 1, "placed_items": {i["id"]: dict(i, location="placed", x=0, y=0) for i in items}, "characters": {}}


c = {"id": "a", "name": "Anna B", "inventory": [], "held_stack": []}
w = world(item("vacuum_cleaner", 4), item("mop", 3), item("bucket", 2), item("toothbrush", 1), item("broom", 3),
          item("phone", 3, category="smartphone"), item("plate", 1), item("duvet", 3))

# a phone (stored as size 3) and a toothbrush: pockets
assert pick_up_item(c, "phone", w)["location"] == "pocket"
assert pick_up_item(c, "toothbrush", w)["location"] == "pocket"
# the vacuum: both hands; then nothing else big
assert pick_up_item(c, "vacuum_cleaner", w)["location"] == "held"
assert pick_up_item(c, "bucket", w) is None and "bucket" in w["placed_items"]
assert "hands are full" in c["cognition"]["staged_knowledge"][-1]
# can't pocket it
from systems.action_router import _route_pocket_item, _route_add_to_stack, _route_put_down_stack
_route_pocket_item(c, w, {"item_id": "vacuum_cleaner"})
assert next(i for i in c["inventory"] if i["id"] == "vacuum_cleaner")["location"] == "held"
# put it down: mop + bucket fit, a second bulky (broom) doesn't
from systems.personal_items import drop_item
drop_item(c, "vacuum_cleaner", w)
assert pick_up_item(c, "mop", w)["location"] == "held"
assert pick_up_item(c, "bucket", w)["location"] == "held"
assert pick_up_item(c, "broom", w) is None
# small things still come along
assert pick_up_item(c, "plate", w)["location"] == "pocket"
print("hands ok")

# the pile
d = {"id": "d", "name": "Dan", "inventory": [], "held_stack": []}
w2 = world(*[item(f"plate{i}", 1) for i in range(10)], item("vacuum_cleaner", 4), item("soap", 1, stack_position="not_stackable"),
           item("duvet", 3), item("pillow", 2))
for i in range(8):
    _route_add_to_stack(d, w2, {"item_id": f"plate{i}"})
assert len(d["held_stack"]) == 8 and H.stack_slots(d) == 8
_route_add_to_stack(d, w2, {"item_id": "plate8"})                      # full
assert len(d["held_stack"]) == 8 and "plate8" in w2["placed_items"]
_route_put_down_stack(d, w2, {})
_route_add_to_stack(d, w2, {"item_id": "vacuum_cleaner"})              # too big for a pile
_route_add_to_stack(d, w2, {"item_id": "soap"})                        # marked not stackable
assert not d["held_stack"]
_route_add_to_stack(d, w2, {"item_id": "duvet"})                       # stacks by default now
_route_add_to_stack(d, w2, {"item_id": "pillow"})
assert [i["id"] for i in d["held_stack"]] == ["duvet", "pillow"]
# a big pile takes both hands: nothing else held
assert pick_up_item(d, "vacuum_cleaner", w2) is None
print("stack ok")

# giving to someone whose hands are full
e = {"id": "e", "name": "Eve", "inventory": [dict(item("vacuum_cleaner", 4), location="held")], "held_stack": []}
f = {"id": "f", "name": "Finn", "inventory": [dict(item("guitar", 3), location="held")], "held_stack": []}
assert give_item(f, e, "guitar", w2) is False and f["inventory"]
print("give ok")

# floor cleaning finds the vacuum kept loose, and an empty bucket will do
from systems import chores
hw = {"tick": 1, "households": {"h": {"home_id": "b1", "building_ids": ["b1"]}}, "props": [
    {"id": "cup", "building_id": "b1", "storage": {"items": [dict(item("mop", 3)), dict(item("bucket", 2))]}}],
      "placed_items": {"v": dict(item("vacuum_cleaner", 4), id="v", location="placed", building_id="b1", kept_here=True)}}
g = {"id": "g", "household_id": "h", "inventory": [], "held_stack": []}
assert chores.find_vacuum_cleaner(g, hw)[0]["id"] == "v"
print("all passed")
